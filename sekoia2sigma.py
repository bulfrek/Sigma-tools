import os
import yaml
import openai
import argparse

# Initialisation du client Almond proxy
client = openai.OpenAI(
    api_key="",
    base_url=""
)

# Génère la logsource avec le LLM Almond
def generate_logsource(title, detection):
    prompt = (
        "Tu es un expert en détection de menaces.\n"
        f"Titre de la règle : {title}\n"
        "Voici la partie detection YAML :\n"
        f"{yaml.dump({'detection': detection})}\n"
        "En te basant sur cela, quelle logsource Sigma conviendrait le mieux ? "
        "Donne uniquement un dictionnaire YAML avec les bons champs (category, product, service si nécessaire)."
    )
    
    response = client.chat.completions.create(
        model="gpt-4o-Nov-24-FR",
        messages=[{"role": "user", "content": prompt}]
    )
    
    try:
        raw_yaml = response.choices[0].message.content
        return yaml.safe_load(raw_yaml)
    except Exception as e:
        print(f"[!] Erreur LLM ou parsing YAML : {e}")
        return None

# Fonction principale
def process_rules(input_dir, output_dir):
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    for filename in os.listdir(input_dir):
        if not filename.endswith((".yml", ".yaml")):
            continue

        input_path = os.path.join(input_dir, filename)
        output_path = os.path.join(output_dir, filename)

        with open(input_path, 'r', encoding='utf-8') as f:
            rule = yaml.safe_load(f)

        # Ajout du champ title
        if 'title' not in rule:
            rule['title'] = os.path.splitext(filename)[0]

        # Ajout du champ logsource
        if 'logsource' not in rule:
            logsource = generate_logsource(rule['title'], rule.get('detection', {}))
            if logsource:
                rule['logsource'] = logsource
            else:
                print(f"[!] Impossible de générer logsource pour {filename}, skipping.")
                continue

        # Écriture du fichier dans le répertoire de sortie
        with open(output_path, 'w', encoding='utf-8') as f:
            yaml.dump(rule, f, sort_keys=False, allow_unicode=True)

        print(f"[✓] Fichier traité : {filename}")

# Entrée en ligne de commande
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ajoute title et logsource aux règles Sigma.")
    parser.add_argument('-i', '--input', required=True, help="Dossier contenant les règles Sigma à traiter")
    parser.add_argument('-o', '--output', required=True, help="Dossier de sortie pour les règles enrichies")

    args = parser.parse_args()
    process_rules(args.input, args.output)
