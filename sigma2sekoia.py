import os
import yaml
import argparse

def extract_detection(input_dir, output_dir):
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    for filename in os.listdir(input_dir):
        if not filename.endswith((".yml", ".yaml")):
            continue

        input_path = os.path.join(input_dir, filename)
        output_path = os.path.join(output_dir, filename)

        try:
            with open(input_path, 'r', encoding='utf-8') as f:
                rule = yaml.safe_load(f)

            if 'detection' not in rule:
                print(f"[!] Pas de champ 'detection' dans {filename}, ignoré.")
                continue

            # On écrit uniquement la section 'detection'
            with open(output_path, 'w', encoding='utf-8') as f:
                yaml.dump(rule['detection'], f, sort_keys=False, allow_unicode=True)

            print(f"[✓] Fichier exporté (Sekoia-style) : {filename}")

        except Exception as e:
            print(f"[!] Erreur lors du traitement de {filename} : {e}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Extrait le champ 'detection' de règles Sigma (format Sekoia).")
    parser.add_argument('-i', '--input', required=True, help="Dossier des règles Sigma complètes")
    parser.add_argument('-o', '--output', required=True, help="Dossier de sortie pour les règles allégées")

    args = parser.parse_args()
    extract_detection(args.input, args.output)
