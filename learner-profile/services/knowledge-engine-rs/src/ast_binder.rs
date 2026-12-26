use serde::{Deserialize, Serialize};
use std::time::Instant;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AstAnalyzeIn {
    pub language: String,
    pub code: String,
    #[serde(default = "default_course")]
    pub course_id: String,
}

fn default_course() -> String {
    "CS301_WAD".to_string()
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AstFinding {
    pub signature: String,
    pub concept_id: String,
    pub kind: String, // "STRENGTH" | "MISCONCEPTION"
    pub line: usize,
    pub weight_delta: f64,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AstAnalyzeOut {
    pub language: String,
    pub normalized_score: f64,
    pub findings: Vec<AstFinding>,
    pub concept_attributions: Vec<crate::types::AttributionIn>,
    pub duration_us: u64,
}

/// Pure-Rust structural AST/pattern analyzer mapping code quality directly to Course Concepts.
pub fn analyze_code_ast(req: &AstAnalyzeIn) -> AstAnalyzeOut {
    let start = Instant::now();
    let lang = req.language.to_lowercase();
    let mut findings = Vec::new();
    let mut score = 0.72_f64;

    let lines: Vec<&str> = req.code.lines().collect();
    let mut has_try = false;
    let mut has_fetch = false;
    let mut fetch_line = 1;
    let mut has_use_effect = false;
    let mut effect_line = 1;
    let mut has_cleanup = false;

    for (idx, line) in lines.iter().enumerate() {
        let ln = idx + 1;
        let low = line.to_lowercase();

        // PHP / SQL security & prepared query checks
        if lang == "php" || lang == "sql" {
            if (low.contains("select ") || low.contains("insert ") || low.contains("update ") || low.contains("delete "))
                && (line.contains("$_GET") || line.contains("$_POST") || line.contains(".$") || line.contains("\"$"))
            {
                findings.push(AstFinding {
                    signature: "ast:sql_raw_interpolation".to_string(),
                    concept_id: "mysql_prepared_queries".to_string(),
                    kind: "MISCONCEPTION".to_string(),
                    line: ln,
                    weight_delta: -0.35,
                    message: "Unsanitized variable interpolated directly into SQL string (SQL Injection risk).".to_string(),
                });
                score -= 0.25;
            }
            if low.contains("->prepare(") || (low.contains("bind_param(") && line.contains('?')) {
                findings.push(AstFinding {
                    signature: "ast:pdo_prepared_binding".to_string(),
                    concept_id: "mysql_prepared_queries".to_string(),
                    kind: "STRENGTH".to_string(),
                    line: ln,
                    weight_delta: 0.30,
                    message: "Parameterized prepared statement binding detected.".to_string(),
                });
                score += 0.14;
            }
            if low.contains("filter_input(") || low.contains("htmlspecialchars(") {
                findings.push(AstFinding {
                    signature: "ast:php_input_sanitisation".to_string(),
                    concept_id: "php_input_sanitisation".to_string(),
                    kind: "STRENGTH".to_string(),
                    line: ln,
                    weight_delta: 0.25,
                    message: "Explicit PHP server-side input filtering / output escaping detected.".to_string(),
                });
                score += 0.10;
            }
        }

        // JS / React / React Native structural checks
        if lang == "javascript" || lang == "js" || lang == "tsx" || lang == "jsx" || lang == "react" {
            if low.contains("try {") || low.contains(".catch(") {
                has_try = true;
            }
            if low.contains("fetch(") {
                has_fetch = true;
                fetch_line = ln;
            }
            if low.contains("addeventlistener(") {
                findings.push(AstFinding {
                    signature: "ast:dom_event_handler".to_string(),
                    concept_id: "js_dom_events".to_string(),
                    kind: "STRENGTH".to_string(),
                    line: ln,
                    weight_delta: 0.22,
                    message: "Standard DOM addEventListener event binding verified.".to_string(),
                });
                score += 0.08;
            }
            if line.contains("useEffect(") {
                has_use_effect = true;
                effect_line = ln;
            }
            if low.contains("return () =>") {
                has_cleanup = true;
            }
        }

        // HTML / CSS checks
        if lang == "html" {
            if low.contains("<img") && !low.contains("alt=") {
                findings.push(AstFinding {
                    signature: "ast:missing_a11y_alt".to_string(),
                    concept_id: "html_semantic_a11y".to_string(),
                    kind: "MISCONCEPTION".to_string(),
                    line: ln,
                    weight_delta: -0.25,
                    message: "<img> element missing semantic alt attribute.".to_string(),
                });
                score -= 0.15;
            }
            if low.contains("required") && low.contains("<input") {
                findings.push(AstFinding {
                    signature: "ast:html_form_constraints".to_string(),
                    concept_id: "html_forms_inputs".to_string(),
                    kind: "STRENGTH".to_string(),
                    line: ln,
                    weight_delta: 0.20,
                    message: "Native HTML5 constraint validation attribute detected.".to_string(),
                });
                score += 0.08;
            }
        }
        if lang == "css" && (low.contains("display: flex") || low.contains("display: grid")) {
            findings.push(AstFinding {
                signature: "ast:modern_css_layout".to_string(),
                concept_id: "css_flexbox_grid".to_string(),
                kind: "STRENGTH".to_string(),
                line: ln,
                weight_delta: 0.25,
                message: "Modern Flexbox/Grid layout rule verified.".to_string(),
            });
            score += 0.10;
        }
    }

    if has_fetch && !has_try {
        findings.push(AstFinding {
            signature: "ast:unhandled_async_fetch".to_string(),
            concept_id: if req.course_id == "CS302_RNM" {
                "rn_fetch_networking".to_string()
            } else {
                "js_async_fetch".to_string()
            },
            kind: "MISCONCEPTION".to_string(),
            line: fetch_line,
            weight_delta: -0.28,
            message: "Network fetch() call lacks try/catch or .catch() rejection handler.".to_string(),
        });
        score -= 0.18;
    } else if has_fetch && has_try {
        findings.push(AstFinding {
            signature: "ast:resilient_async_fetch".to_string(),
            concept_id: if req.course_id == "CS302_RNM" {
                "rn_fetch_networking".to_string()
            } else {
                "js_async_fetch".to_string()
            },
            kind: "STRENGTH".to_string(),
            line: fetch_line,
            weight_delta: 0.28,
            message: "Resilient async fetch() with explicit error handling verified.".to_string(),
        });
        score += 0.12;
    }

    if has_use_effect && !has_cleanup && req.code.contains("setInterval") {
        findings.push(AstFinding {
            signature: "ast:react_effect_missing_cleanup".to_string(),
            concept_id: "react_effect_lifecycle".to_string(),
            kind: "MISCONCEPTION".to_string(),
            line: effect_line,
            weight_delta: -0.30,
            message: "useEffect registers timer/subscription without cleanup teardown function.".to_string(),
        });
        score -= 0.20;
    } else if has_use_effect && has_cleanup {
        findings.push(AstFinding {
            signature: "ast:react_clean_hooks".to_string(),
            concept_id: "react_effect_lifecycle".to_string(),
            kind: "STRENGTH".to_string(),
            line: effect_line,
            weight_delta: 0.25,
            message: "Clean React useEffect lifecycle teardown verified.".to_string(),
        });
        score += 0.12;
    }

    let mut concept_weights: std::collections::HashMap<String, f64> = std::collections::HashMap::new();
    for f in &findings {
        let entry = concept_weights.entry(f.concept_id.clone()).or_insert(0.0);
        *entry = (*entry + f.weight_delta.abs()).clamp(0.2, 1.0);
    }
    if concept_weights.is_empty() {
        let fallback_c = match lang.as_str() {
            "php" => "php_syntax_ControlFlow",
            "sql" => "mysql_schema_joins",
            "html" => "html_structure",
            "css" => "css_selectors_box",
            "tsx" | "jsx" | "react" => "react_components_jsx",
            _ => "js_syntax_types",
        };
        concept_weights.insert(fallback_c.to_lowercase(), 0.7);
    }

    let attributions = concept_weights
        .into_iter()
        .map(|(concept_id, weight)| crate::types::AttributionIn { concept_id, weight })
        .collect();

    AstAnalyzeOut {
        language: lang,
        normalized_score: (score.clamp(0.05, 0.99) * 1000.0).round() / 1000.0,
        findings,
        concept_attributions: attributions,
        duration_us: start.elapsed().as_micros() as u64,
    }
}
