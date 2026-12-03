"""
Intelligent CAD Review Comment Classifier for Atlas Copco DrawLogAI
Supports:
- Local Ollama LLM (Llama 3.1 8B, Qwen 2.5 7B, Llama 3.2 3B) via REST API
- Cloud Enterprise API (Azure OpenAI / OpenAI / Anthropic)
- Graceful fallback to legacy TF-IDF + Logistic Regression if LLM is unreachable
"""

import os
import json
import logging
import requests
import joblib

logger = logging.getLogger(__name__)

# Complete Atlas Copco CAD-Q Error Code Taxonomy
ATLAS_COPCO_TAXONOMY = {
    "P1": "Surface Roughness",
    "P2": "General Tolerance - Dimensioning",
    "P3": "Welding Tolerance / Class",
    "P4": "2D Drawing - Detail Drawing / General Drawing Practice",
    "P5": "General Tolerance - Dimensioning + GD&T",
    "P6": "Detail Drawing Creation + Engineering Standards Navigation",
    "P7": "Detail Drawing Creation + Engineering Standards Navigation",
    "P9": "Welding Tolerance / Class",
    "P12": "Engineering Standards Navigation + Drawing Review Competence",
    "P13": "Detail Drawing Creation",
    "P14": "BPCS BOM Understanding + Enovia Error Solving",
    "P15": "Enovia - BOM Management / Understanding",
    "P16": "Enovia - Error Solving",
    "P17": "Detail Drawing Creation + Material Used in IAT - Pipe, Flange",
    "P18": "Sheetmetal Part Design + Detail Drawing Creation",
    "P19": "Engineering Standards Navigation + Detail Drawing Creation",
    "P20": "Detail Drawing Creation",
    "P22": "2D Drawing - Detail Drawing / General Drawing Practice + Rebranding Prerequisite",
    "P23": "Drawing Review Competence / CAD-Q Checklist Refresher",
    "P24": "2D Drawing - Detail Drawing / General Drawing Practice",
    "P25": "Dimension / Installation / Instruction Drawing",
    "P26": "2D Drawing - Detail Drawing / General Drawing Practice",
    "P27": "2D Drawing - Detail Drawing / General Drawing Practice",
    "P28": "GD&T + General Tolerance - Dimensioning",
    "P29": "General Tolerance - Dimensioning",
    "P30": "GD&T",
    "P31": "Enovia - CA/CO Creation",
    "P32": "Welding Tolerance / Class",
    "P33": "Surface Roughness",
    "P34": "2D Drawing - Detail Drawing / General Drawing Practice",
    "P35": "Enovia - New Number Reservation",
    "P36": "Engineering Standards Navigation",
    "P37": "Engineering Standards Navigation",
    "P38": "2D Drawing - Detail Drawing / General Drawing Practice",
    "P39": "GD&T + Detail Drawing Creation + Drawing Review Competence",
    "P40": "PED Category Calculations + Declaration of Conformity",
    "P41": "General Tolerance - Dimensioning",
    "P42": "BPCS BOM Creation + BOM Understanding",
    "P43": "Enovia - BOM Management / Understanding + Engineering Standards Navigation",
    "P44": "Detail Drawing Creation",
    "P46": "2D Drawing - Detail Drawing / General Drawing Practice",
    "P47": "Drawing Review Competence / CAD-Q Checklist Refresher",
    "P48": "BPCS BOM Creation + Enovia BOM Management",
    "P49": "Jira Ticket / STD Call / IT Service Desk Call",
    "P50": "Drawing Review Competence / CAD-Q Checklist Refresher",
    "P51": "Enovia - BOM Management / Understanding",
    "P57": "Enovia - Error Solving + Enovia BOM Management",
    "P58": "Engineering Standards Navigation",
    "P59": "Rebranding Prerequisite",
    "P70": "DN and ECO Approval Process"
}

SYSTEM_PROMPT = f"""You are an expert Senior CAD Quality Assurance Engineer at Atlas Copco.
Your task is to analyze reviewer markup comments from engineering drawings and accurately classify them into official Atlas Copco Drawing Quality Error Codes.

Here is the official error catalog:
{json.dumps(ATLAS_COPCO_TAXONOMY, indent=2)}

Special Classification Guidelines:
1. "Ra", "roughness", "grinding", "finish", "N6/N7/N8", "machining texture" -> P1 (Surface Roughness) or P33.
2. "tolerance", "linear dimension", "missing dimension", "title block tolerance", "+/-" -> P2 (General Tolerance - Dimensioning).
3. "weld", "fillet", "groove", "throat thickness", "AWS", "ISO 2553" -> P3 (Welding Tolerance / Class).
4. "datum", "perpendicularity", "flatness", "concentricity", "true position", "cylindricity", "runout", "GD&T" -> P30 (GD&T) or P5/P28.
5. "BOM", "bill of materials", "part number mismatch", "balloon", "item count", "Enovia", "BPCS" -> P15 or P14 (BOM Management).
6. "sheetmetal", "bend deduction", "bend radius", "relief notch" -> P18 (Sheetmetal Part Design).
7. "PED", "pressure vessel", "CE mark", "Declaration of Conformity" -> P40 (PED Category Calculations).
8. "ECO", "DN", "engineering change order", "approval stamp" -> P70 (DN and ECO Approval Process).
9. If the comment is purely positive/administrative (e.g., "Approved", "Looks good", "Check with manager") and has NO defect, output "P0" with category "No Error / Administrative".

You MUST reply ONLY with a valid JSON object with the following schema:
{{
  "primary_error_code": "P1",
  "category": "Surface Roughness",
  "secondary_error_codes": [],
  "confidence": 0.95,
  "reasoning": "Brief technical explanation of why this error code was selected",
  "suggested_action": "Clear instructions for the draftsperson on how to fix the CAD drawing"
}}
Do NOT output markdown backticks, explanations, or any text other than the raw JSON object.
"""

class IntelligentCADClassifier:
    def __init__(self, 
                 ollama_url="http://localhost:11434", 
                 model_name="llama3.1:8b", 
                 fallback_model_path=None, 
                 fallback_vec_path=None):
        self.ollama_url = os.getenv("OLLAMA_URL", ollama_url)
        self.model_name = os.getenv("OLLAMA_MODEL", model_name)
        self.legacy_model = None
        self.legacy_vectorizer = None
        
        # Load legacy model as fallback if paths provided
        base_dir = os.path.dirname(os.path.abspath(__file__))
        f_model = fallback_model_path or os.path.join(base_dir, "error_code_classifier_model.pkl")
        f_vec = fallback_vec_path or os.path.join(base_dir, "tfidf_vectorizer.pkl")
        
        if os.path.exists(f_model) and os.path.exists(f_vec):
            try:
                self.legacy_model = joblib.load(f_model)
                self.legacy_vectorizer = joblib.load(f_vec)
                logger.info("Legacy TF-IDF model loaded successfully as fallback.")
            except Exception as e:
                logger.warning(f"Could not load legacy model: {e}")

    def is_ollama_alive(self):
        """Check if local Ollama daemon is running."""
        try:
            r = requests.get(f"{self.ollama_url}/api/tags", timeout=1.5)
            return r.status_code == 200
        except Exception:
            return False

    def classify_with_llm(self, comment: str):
        """Send prompt to Ollama or OpenAI-compatible endpoint."""
        url = f"{self.ollama_url}/api/generate"
        payload = {
            "model": self.model_name,
            "system": SYSTEM_PROMPT,
            "prompt": f"CAD Reviewer Markup Comment to classify:\n\"{comment}\"",
            "stream": False,
            "format": "json",
            "options": {
                "temperature": 0.1,  # Low temperature for deterministic classification
                "top_p": 0.9
            }
        }
        
        response = requests.post(url, json=payload, timeout=30)
        response.raise_for_status()
        data = response.json()
        raw_text = data.get("response", "").strip()
        
        # Parse JSON
        result = json.loads(raw_text)
        return result

    def classify_with_legacy(self, comment: str):
        """Fallback to existing TF-IDF + Logistic Regression."""
        if not self.legacy_model or not self.legacy_vectorizer:
            return {
                "primary_error_code": "UNKNOWN",
                "category": "Unknown Error",
                "secondary_error_codes": [],
                "confidence": 0.0,
                "reasoning": "Fallback model not available",
                "suggested_action": "Manual review required"
            }
            
        vec = self.legacy_vectorizer.transform([comment])
        pred = self.legacy_model.predict(vec)[0]
        # Clean prefix if needed
        clean_code = pred if pred.startswith("P") else f"P{pred}"
        category = ATLAS_COPCO_TAXONOMY.get(clean_code, "CAD Quality Issue")
        
        return {
            "primary_error_code": clean_code,
            "category": category,
            "secondary_error_codes": [],
            "confidence": 0.50,
            "reasoning": "Classified using legacy TF-IDF keyword vectorizer (fallback mode)",
            "suggested_action": f"Verify drawing against {category} standard."
        }

    def classify(self, comment: str):
        """Unified classifier: Tries LLM first, gracefully falls back to legacy model."""
        if not comment or comment == "No annotations found":
            return None
            
        if self.is_ollama_alive():
            try:
                res = self.classify_with_llm(comment)
                res["engine"] = f"Ollama ({self.model_name})"
                return res
            except Exception as e:
                logger.warning(f"Ollama call failed ({e}), using legacy fallback.")
                
        # Fallback
        res = self.classify_with_legacy(comment)
        res["engine"] = "Legacy TF-IDF (Fallback)"
        return res

    def classify_batch(self, comments: list):
        """Classify a list of annotations extracted from a PDF."""
        results = []
        for c in comments:
            r = self.classify(c)
            if r:
                results.append(r)
        return results
