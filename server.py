from flask import Flask, render_template, request, jsonify
import os
import openai
import subprocess
from pathlib import Path
from sigma.rule import SigmaRule
from sigma.collection import SigmaCollection
from sigma.rule import SigmaRule
from sigma.collection import SigmaCollection
from sigma.backends.splunk import SplunkBackend
from sigma.backends.kusto import KustoBackend
from sigma.pipelines.splunk import splunk_windows_pipeline
from sigma.pipelines.microsoftxdr import microsoft_xdr_pipeline
from sigma.pipelines.sentinelasim import sentinel_asim_pipeline
import yaml


client = openai.OpenAI(
    api_key="",
    base_url="" 
)

app = Flask(__name__)
BASE_DIR = os.path.abspath("sigma_rules")
OUTPUT_DIR = "translated_rules_cli_sigma"

# Define only the necessary backends
BACKENDS_WITH_PIPELINES = {
    "kql": ["pipeline_kql.yml"],
    "splunk": ["pipeline_spl.yml"],
    "secops" : ["secops_udm"]
}

BACKEND_CLI_MAPPING = {
    "kql": "kusto",  # map kql to kusto for sigma CLI
    "splunk": "splunk"
}

def get_file_tree(current_dir):
    items = []
    for entry in os.scandir(current_dir):
        rel_path = os.path.relpath(entry.path, BASE_DIR)
        if entry.is_dir():
            items.append({
                "type": "dir",
                "name": entry.name,
                "path": rel_path,
                "children": get_file_tree(entry.path)
            })
        elif entry.name.endswith(('.yml', '.yaml')):
            items.append({
                "type": "file",
                "name": entry.name,
                "path": rel_path
            })
    return sorted(items, key=lambda x: (x['type'] != 'dir', x['name'].lower()))

def secure_path(path):
    safe_path = os.path.normpath(os.path.join(BASE_DIR, path))
    if not safe_path.startswith(BASE_DIR):
        raise ValueError("Invalid path")
    return safe_path

@app.route("/", methods=["GET", "POST"])
@app.route("/", methods=["GET", "POST"])
def index():
    file_tree = get_file_tree(BASE_DIR)
    translated_result = None
    error_message = None

    if request.method == "POST":
        sigma_rule_text = request.form.get("input-box", "")
        target_backend = request.form.get("translator")
        engine_choice = request.form.get("engine")  # 'cli' or 'python' or 'ai'
        enhance_llm = "enhance_llm" in request.form 
        standardisation_button = "standardisation" in request.form 

        try:
            if engine_choice == "cli":
                translated_result = translate_with_cli(sigma_rule_text, target_backend)
            elif engine_choice == "python":
                translated_result = translate_with_python(sigma_rule_text, target_backend)
            elif engine_choice == "ai":
                translated_result = translate_with_openai_api(sigma_rule_text, target_backend)
            else:
                error_message = "Invalid engine selected"

            if enhance_llm and translated_result:
                translated_result = rule_enhancing(translated_result)
            if standardisation_button and translated_result:
                translated_result = add_standardisation(target_backend, translated_result)

        except Exception as e:
            error_message = f"Translation error: {e}"

    return render_template("index.html", file_tree=file_tree, result=translated_result, error_message=error_message)

@app.route("/load_file")
def load_file():
    rel_path = request.args.get("filename", "")
    try:
        full_path = secure_path(rel_path)
        with open(full_path, "r", encoding="utf-8") as f:
            return f.read()
    except Exception as e:
        return f"Error loading file: {e}", 400

@app.route("/sekoia", methods=["GET", "POST"])
def sekoia():
    sigma_rule = ""
    sekoia_rule = ""
    error_message = None

    if request.method == "POST":
        sigma_rule = request.form.get("sigma_rule", "")

        try:
            rule_yaml = yaml.safe_load(sigma_rule)

            if "detection" not in rule_yaml:
                error_message = "No 'detection' field found in the YAML input."
            else:
                # Extract just the detection section
                sekoia_rule = yaml.dump(rule_yaml["detection"], sort_keys=False, allow_unicode=True)

        except Exception as e:
            error_message = f"Failed to parse YAML: {str(e)}"

    return render_template("convert_sekoia.html", sigma_rule=sigma_rule, sekoia_rule=sekoia_rule, error_message=error_message)


def translate_with_openai_api(rule_content: str, target: str) -> str:

    if target not in BACKENDS_WITH_PIPELINES:
        raise ValueError("Unsupported target")

    system_prompt = (
        "You are a cybersecurity expert specialized in SIEM and Sigma rules. "
        "Your task is to accurately translate Sigma detection rules into specific query languages used by security platforms. "
        "Ensure that the translated rule preserves the logic and intent of the original Sigma rule, "
        "including filters, conditions, and field mappings. "
        "Use correct syntax for the target query language and adapt field names appropriately "
        "based on common mappings for that platform (e.g., 'Image' to 'ProcessName' in KQL, or 'CommandLine' as is). "
        "Avoid including YAML or Sigma markup in the output — only return the translated query in the target language. "
        "If the rule contains unsupported constructs for the target, provide the best-effort translation with comments or clear indication. "
        "Be concise, accurate, and prioritize security detection fidelity."
        "Please just provide the  query, i just want to past it, dont explain it or comment it and do not add the comment adding the specified language, you dont have to include the triple or the simple ` to say it's a code, its already in charge"
        "Please do not forget to add the log source for exemple in splunk : index=something or index=* when you dont know and in kql you have to provide the log source on the first line like for exemple SecurityEvent or WindowsEvent or Syslogs, put the apropriate log source everytime"
    )


    user_prompt = (
        f"Translate this Sigma rule to {target.upper()}:\n\n"
        f"{rule_content.strip()}"
    )

    try:
        response = client.chat.completions.create(
            model="gpt-4.1",  # Or gpt-4-turbo depending on your plan
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
        )

        return response.choices[0].message.content.strip()

    except Exception as e:
        return f"# === ERROR: {str(e)} ==="
        
def translate_with_cli(rule_content, target):
    if target not in BACKENDS_WITH_PIPELINES:
        raise ValueError("Unsupported target")

    temp_dir = Path("tmp_input")
    temp_dir.mkdir(exist_ok=True)
    temp_file = temp_dir / "rule.yml"
    with open(temp_file, "w", encoding="utf-8") as f:
        f.write(rule_content)

    full_output = ""
    backend_for_cli = BACKEND_CLI_MAPPING[target]  # Map frontend target to CLI backend

    for pipeline in BACKENDS_WITH_PIPELINES[target]:
        output_path = Path(OUTPUT_DIR) / pipeline
        output_path.mkdir(parents=True, exist_ok=True)
        output_file = output_path / "translated.txt"
        command = [
            "sigma", "convert",
            "-t", backend_for_cli, 
            "-p", pipeline,
            str(temp_file)
        ]

        try:
            result = subprocess.run(command, capture_output=True, text=True, check=True)
            output = f"{result.stdout}"
            full_output += output

            with open(output_file, "w", encoding="utf-8") as out_f:
                out_f.write(result.stdout)

        except subprocess.CalledProcessError as e:
            error_message = f"\n# === ERROR for {target.upper()} | {pipeline} ===\n{e.stderr.strip()}"
            full_output += error_message

    return full_output.strip()

def translate_with_python(rule_content: str, target: str) -> str:
    if target not in BACKENDS_WITH_PIPELINES:
        raise ValueError("Unsupported target")

    full_output = ""
    output_dir = Path(OUTPUT_DIR)

    # Parse YAML once
    yaml_dict = yaml.safe_load(rule_content)

    for pipeline_name in BACKENDS_WITH_PIPELINES[target]:
        pipeline_output_dir = output_dir / pipeline_name
        pipeline_output_dir.mkdir(parents=True, exist_ok=True)
        output_file = pipeline_output_dir / "translated.txt"

        try:
            if target == "kql":
                backend = KustoBackend()
                # Create SigmaRule fresh for each pipeline
                rule = SigmaRule.from_dict(yaml_dict)

                # Apply pipelines depending on pipeline_name
                if pipeline_name == "azure_monitor":
                    microsoft_xdr_pipeline(transform_parent_image=True).apply(rule)
                elif pipeline_name == "sentinel_asim":
                    sentinel_asim_pipeline().apply(rule)
                else:
                    raise ValueError(f"Unknown pipeline for KQL: {pipeline_name}")

                results = backend.convert_rule(rule)
                output_text = "\n".join(results)

            elif target == "splunk":
                backend = SplunkBackend(processing_pipeline=splunk_windows_pipeline())
                rule = SigmaRule.from_dict(yaml_dict)
                collection = SigmaCollection([rule])
                results = backend.convert(collection)
                output_text = "\n".join(results)

            else:
                raise ValueError(f"Unsupported target: {target}")

            # Format output with header comment like your CLI function
            # header = f"\n# === {target.upper()} | {pipeline_name} ===\n"
            full_output += output_text

            # Save output to file
            with open(output_file, "w", encoding="utf-8") as f_out:
                f_out.write(output_text)

        except Exception as e:
            error_msg = f"\n# === ERROR for {target.upper()} | {pipeline_name} ===\n{str(e)}"
            full_output += error_msg

    return full_output.strip()

def rule_enhancing(rule_content: str) -> str:
    system_prompt = """
You help improve the formatting and clarity of translated Sigma detection queries. 
Your goal is to refine the structure of the query without changing its meaning.

Guidelines:
- Format the query for better readability: use consistent indentation and line breaks.
- Clean minor syntax inconsistencies (e.g., spacing, quotation).
- Do not rewrite or re-interpret the query logic.
- Return only the improved query, without explanation or comments.
- dont forget to add the pipes when returning to the line at the beggining of each line exept the first one
- when adding a condition, donct forget the "where" in every case
"""



    user_prompt = (
        f"Enhance this rule:\n\n"
        f"{rule_content.strip()}"
    )

    try:
        response = client.chat.completions.create(
            model="gpt-4.1",  # Or gpt-4-turbo depending on your plan
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
        )
        return response.choices[0].message.content.strip()

    except Exception as e:
        return f"# === ERROR: {str(e)} ==="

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

def add_standardisation(backend, rule):
    if backend == "kql":
        standardisation = "| project TimeGenerated, Computer, Account, EventID" 
    elif backend == "splunk":
        standardisation = "| fillnull value=\"N/A\"\n| eval first_time = strftime(first_time, \"%Y-%m-%d %H:%M:%S\"), last_time = strftime(last_time, \"%Y-%m-%d %H:%M:%S\")\n| rename values(*) as *" 
    else:
        standardisation = "No backend choosen"

    complete_rule = rule + "\n" + standardisation
    return complete_rule
if __name__ == "__main__":
    os.makedirs(BASE_DIR, exist_ok=True)
    app.run(debug=True)
