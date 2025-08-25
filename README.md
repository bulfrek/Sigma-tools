# Sigma Tools

This repository contains some tools and a POC that permits to traduce Sigma rules into Splunk and KQL rules with different solutions (sigma-cli, pySigma and OpenAI LLM), enhancing it with LLM and adding standardisation. 

## Using the POC

This POC does not contains the Sigma rules but plenty of GitHub repos exists to find them.

The pipelines have to be written too in order to propose correct field mapping for both backends and postprocessing

To use the LLM you also need an OpenAI API key to enter in server.py

First install the requirements : 

```
pip install -r requirements.txt
```
You then just need to run server.py thay will be opened by default on the port 5000 localy
```
python3 server.py
```

## Other tools

Other tools are present such as 

- sigma to sekoia standard translator
- sekoia to sigma standard translator
- KQL rule complexity evaluator 
- Splunk rule complexity evaluator 

For more information about the translation just use 
```
python3 splunk_complexity --help
python3 kql_complexity --help
```