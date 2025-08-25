import re
import argparse
import os
from collections import defaultdict

# Commandes KQL considérées comme coûteuses ou complexes
COSTLY_COMMANDS = [
    "join", "union", "mv-expand", "summarize", "project-away",
    "extend", "parse", "make-series", "invoke", "fork", "evaluate"
]

def remove_standardized_lines(kql_query: str) -> str:
    patterns = [
    r"let\s+whitelistedElements\s*=\s*\(.*?\);\s*",
    r"let\s+detectionRule\s*=\s*\(.*?\);\s*",
    r"^\s*detectionRule\s*\|\s*join\s+kind\s*=[^\n]*\n?",
    r'\|\s*\|+', '|',
    r'\|\s*project*[^\|]+',
    r"\|\s*extend\s+[^()]*$"
]
    

    cleaned = kql_query
    for pat in patterns:
        cleaned = re.sub(pat, '', cleaned, flags=re.IGNORECASE)
    return cleaned.strip(" |")

def evaluate_kql_complexity(kql_query: str):
    complexity = {
        "pipe_count": kql_query.count("|"),
        "costly_commands": [],
    }

    for command in COSTLY_COMMANDS:
        if re.search(rf"\b{re.escape(command)}\b", kql_query, re.IGNORECASE):
            complexity["costly_commands"].append(command)

    score = 0
    score += min(complexity["pipe_count"], 20) * 0.25
    score += len(complexity["costly_commands"]) * 0.8
    score = min(score, 10.0)
    complexity["score_over_10"] = round(score, 1)

    complexity["requires_correlation"] = bool(re.search(r"\bTimeGenerated\b", kql_query, re.IGNORECASE) or re.search(r"(>=|<=|>|<)\s*\d+", kql_query))

    if "join" in complexity["costly_commands"]:
        complexity["translation_possibility_percent"] = 0
    else:
        complexity["translation_possibility_percent"] = max(0, int(100 - (score * 10)))

    return complexity

def analyze_kql_rule(kql, input_path=""):
    kql_clean = remove_standardized_lines(kql)
    result = evaluate_kql_complexity(kql_clean)

    lines = [
        "🧠 Analyse de complexité KQL",
        f"Fichier analysé           : {input_path}" if input_path else "",
        "-" * 40,
        "Requête KQL simplifiée    :",
        kql_clean,
        "-" * 40,
        f"Nombre de pipes           : {result['pipe_count']}",
        f"Commandes coûteuses       : {', '.join(result['costly_commands']) or 'Aucune'}",
        f"Score de complexité /10   : {result['score_over_10']}",
        f"🔁 Possibilité de traduction Sigma : {result['translation_possibility_percent']}%",
    ]

    if "join" in result["costly_commands"]:
        lines.append("❌ Intraduisible automatiquement : présence de 'join'")

    if result.get("requires_correlation"):
        lines.append("⚠️  Traductible uniquement par corrélation : présence de 'TimeGenerated' ou d'une comparaison numéraire")

    return "\n".join([line for line in lines if line])

def analyze_file(input_file):
    with open(input_file, "r", encoding="utf-8") as f:
        kql = f.read().strip()
    return analyze_kql_rule(kql, input_file)

def save_rules_by_percentage_category(results_by_file, output_dir):
    percentage_buckets = {
        "100%": [],
        "90-99%": [],
        "70-89%": [],
        "50-69%": [],
        "30-49%": [],
        "1-29%": [],
        "0%": []
    }

    for filename, data in results_by_file.items():
        percent = data["translation_possibility_percent"]
        if percent == 100:
            bucket = "100%"
        elif percent >= 90:
            bucket = "90-99%"
        elif percent >= 70:
            bucket = "70-89%"
        elif percent >= 50:
            bucket = "50-69%"
        elif percent >= 30:
            bucket = "30-49%"
        elif percent >= 1:
            bucket = "1-29%"
        else:
            bucket = "0%"

        percentage_buckets[bucket].append((filename, data["original_rule"]))

    for bucket, rules in percentage_buckets.items():
        if rules:
            bucket_path = os.path.join(output_dir, f"{bucket.replace('%','')}_percent_rules.kql")
            with open(bucket_path, "w", encoding="utf-8") as f:
                for filename, rule in rules:
                    rule_clean = remove_standardized_lines(rule)
                    f.write(f"### {filename} ###\n")
                    f.write(rule_clean + "\n\n")

def process_directory(input_dir, output_dir):
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    stats = {
        "total": 0,
        "score_sum": 0.0,
        "translation_sum": 0,
        "by_range": defaultdict(int),
        "join_count": 0,
        "correlation_required": 0
    }

    results_by_file = {}

    for root, _, files in os.walk(input_dir):
        for file in files:
            if file.lower().endswith(('.kql')):
                input_path = os.path.join(root, file)
                try:
                    with open(input_path, 'r', encoding='utf-8') as f:
                        kql = f.read().strip()
                    kql_clean = remove_standardized_lines(kql)
                    result = evaluate_kql_complexity(kql_clean)
                    # Stats
                    stats["total"] += 1
                    stats["score_sum"] += result["score_over_10"]
                    stats["translation_sum"] += result["translation_possibility_percent"]
                    percent = result["translation_possibility_percent"]
                    if percent == 100:
                        stats["by_range"]["100%"] += 1
                    elif percent >= 90:
                        stats["by_range"]["90-99%"] += 1
                    elif percent >= 70:
                        stats["by_range"]["70-89%"] += 1
                    elif percent >= 50:
                        stats["by_range"]["50-69%"] += 1
                    elif percent >= 30:
                        stats["by_range"]["30-49%"] += 1
                    elif percent >= 1:
                        stats["by_range"]["1-29%"] += 1
                    else:
                        stats["by_range"]["0%"] += 1

                    if "join" in result["costly_commands"]:
                        stats["join_count"] += 1
                    if result.get("requires_correlation"):
                        stats["correlation_required"] += 1

                    results_by_file[file] = {
                        "translation_possibility_percent": percent,
                        "original_rule": kql
                    }

                except Exception as e:
                    print(f"[ERROR] {input_path} : {e}")

    generate_global_report(stats, output_dir)
    save_rules_by_percentage_category(results_by_file, output_dir)

def generate_global_report(stats, output_dir):
    report_path = os.path.join(output_dir, "global_report_kql.txt")

    lines = []
    lines.append("📊 Rapport global d'analyse KQL")
    lines.append("=" * 40)
    lines.append(f"Nombre total de règles traitées       : {stats['total']}")
    if stats["total"] > 0:
        avg_score = round(stats["score_sum"] / stats["total"], 2)
        avg_trans = round(stats["translation_sum"] / stats["total"], 2)
    else:
        avg_score = avg_trans = 0.0
    lines.append(f"Score de complexité moyen (/10)       : {avg_score}")
    lines.append(f"Pourcentage moyen de traduction Sigma : {avg_trans}%\n")

    lines.append("📈 Répartition des règles par pourcentage de traduction :")
    for k in ["100%", "90-99%", "70-89%", "50-69%", "30-49%", "1-29%", "0%"]:
        lines.append(f" - {k:<8} : {stats['by_range'][k]} règles")

    lines.append("\n🔍 Cas particuliers :")
    lines.append(f" - Règles contenant 'join' : {stats['join_count']}")
    lines.append(f" - Règles nécessitant une corrélation (présence d'un TimeGenerated) : {stats['correlation_required']}")
    lines.append("")

    report_text = "\n".join(lines)

    with open(report_path, 'w', encoding='utf-8') as report:
        report.write(report_text)

    print("\n" + report_text)
    print(f"✅ Rapport global enregistré dans : {report_path}")

def main():
    parser = argparse.ArgumentParser(description="Évalue la complexité d'une ou plusieurs règles KQL.")
    parser.add_argument("-f", "--file", help="Fichier KQL à analyser")
    parser.add_argument("-d", "--directory", help="Répertoire contenant des règles KQL à analyser récursivement")
    parser.add_argument("-o", "--output", help="Répertoire de sortie pour résultats (avec -d obligatoire)", default="results_kql")

    args = parser.parse_args()

    if args.directory:
        process_directory(args.directory, args.output)
    elif args.file:
        result = analyze_file(args.file)
        print(result)
    else:
        print("Erreur : spécifiez un fichier avec -f ou un dossier avec -d.")

if __name__ == "__main__":
    main()
