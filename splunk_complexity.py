import os
import re
import argparse
from collections import defaultdict

COSTLY_COMMANDS = [
    "join", "transaction", "regex", "rex", "spath", "eval", "map",
    "subsearch", "lookup", "multikv", "reverse", "search", "where", "append"
]

def remove_standardized_lines(spl_query: str) -> str:
    patterns = [
        r'\|\s*fillnull*[^\|]+',
        r'\|\s*stats*[^\|]+',
        r'\|\s*rename\s+values\(.*\)\s+as\s+.*',
        r'\|\s*eval\s+first_time\s*=\s*strftime\(first_time,.*last_time\s*=\s*strftime\(last_time,.*\)',
        r'\|\s*table.*[^\|]+',
        r'\|\s*search\s+NOT\s*\[\s*\|\s*inputlookup\s+[^\]]+',
        r'\|\s*collect*[^\|]+',
        r'\`comment*[^\|]+',
        r'`alerts-summary`'
    ]
    cleaned = spl_query
    for pat in patterns:
        cleaned = re.sub(pat, '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\|\s*\|+', '|', cleaned)
    cleaned = "\n".join(line for line in cleaned.splitlines() if line.strip() != "]")
    cleaned = "\n".join(line for line in cleaned.splitlines() if line.strip())
    cleaned = "\r".join(line for line in cleaned.splitlines() if line.strip())
    return cleaned.strip(" |")

def evaluate_spl_complexity(spl_query):
    complexity = {
        "pipe_count": spl_query.count("|"),
        "costly_commands": [],
    }

    for command in COSTLY_COMMANDS:
        if re.search(rf"\b{command}\b", spl_query, re.IGNORECASE):
            complexity["costly_commands"].append(command)

    score = 0
    score += min(complexity["pipe_count"], 20) * 0.25
    score += len(complexity["costly_commands"]) * 0.8
    score = min(score, 10.0)
    complexity["score_over_10"] = round(score, 1)

    if "join" in complexity["costly_commands"]:
        complexity["translation_possibility_percent"] = 0
    else:
        complexity["translation_possibility_percent"] = max(0, int(100 - (score * 10)))

    complexity["requires_correlation"] = bool(
    re.search(r"\bTimeGenerated\b", spl_query, re.IGNORECASE) or re.search(r"(>=|<=|>|<)\s*\d+", spl_query)
)
    return complexity

def analyze_spl_rule(spl, input_path=""):
    spl_cleaned = remove_standardized_lines(spl)
    result = evaluate_spl_complexity(spl_cleaned)
    lines = [
        "🧠 Analyse de complexité SPL",
        f"Fichier analysé           : {input_path}" if input_path else "",
        "-" * 40,
        f"Requête SPL simplifiée    : {spl_cleaned}",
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
    return "\n".join([line for line in lines if line]), result, spl_cleaned

def write_rule_by_range(output_dir, range_key, rule_name, rule_content):
    subfile = os.path.join(output_dir, f"{range_key}_rules.spl")
    with open(subfile, "a", encoding="utf-8") as f:
        f.write(f"=== {rule_name} ===\n{rule_content}\n\n")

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
    for root, _, files in os.walk(input_dir):
        for file in files:
            if file.lower().endswith(('.spl', '.txt')):
                input_path = os.path.join(root, file)
                try:
                    with open(input_path, 'r', encoding='utf-8') as f:
                        spl = f.read().strip()
                    report_text, result, spl_clean = analyze_spl_rule(spl, input_path)
                    stats["total"] += 1
                    stats["score_sum"] += result["score_over_10"]
                    stats["translation_sum"] += result["translation_possibility_percent"]
                    percent = result["translation_possibility_percent"]
                    if percent == 100:
                        range_key = "100%"
                    elif percent >= 90:
                        range_key = "90-99%"
                    elif percent >= 70:
                        range_key = "70-89%"
                    elif percent >= 50:
                        range_key = "50-69%"
                    elif percent >= 30:
                        range_key = "30-49%"
                    elif percent >= 1:
                        range_key = "1-29%"
                    else:
                        range_key = "0%"
                    stats["by_range"][range_key] += 1
                    write_rule_by_range(output_dir, range_key, file, spl_clean)
                    if "join" in result["costly_commands"]:
                        stats["join_count"] += 1
                    if result.get("requires_correlation"):
                        stats["correlation_required"] += 1
                except Exception as e:
                    print(f"[ERROR] {input_path} : {e}")
    generate_global_report(stats, output_dir)

def generate_global_report(stats, output_dir):
    report_path = os.path.join(output_dir, "global_report_spl.txt")
    lines = []
    lines.append("📊 Rapport global d'analyse SPL")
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
    parser = argparse.ArgumentParser(description="Évalue la complexité SPL d'une ou plusieurs règles.")
    parser.add_argument("-f", "--file", help="Fichier SPL à analyser")
    parser.add_argument("-d", "--directory", help="Répertoire contenant des règles SPL à analyser récursivement")
    parser.add_argument("-o", "--output", help="Répertoire de sortie pour résultats", default="results_spl")
    args = parser.parse_args()
    if args.directory:
        process_directory(args.directory, args.output)
    elif args.file:
        with open(args.file, "r", encoding="utf-8") as f:
            spl = f.read().strip()
        report, _, _ = analyze_spl_rule(spl, args.file)
        print(report)
    else:
        print("Erreur : spécifiez un fichier avec -f ou un dossier avec -d.")

if __name__ == "__main__":
    main()
