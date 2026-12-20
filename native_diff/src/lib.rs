use pyo3::prelude::*;
use std::collections::HashMap;

/// Fast differential folded-stack aggregator in Rust.
/// Compile with `maturin develop --release` when Rust/Cargo is installed.
#[pyfunction]
fn diff_folded(baseline: &str, current: &str) -> PyResult<Vec<(String, i64, i64, i64)>> {
    let parse = |text: &str| -> HashMap<String, i64> {
        let mut map = HashMap::new();
        for line in text.lines() {
            let trimmed = line.trim();
            if trimmed.is_empty() || trimmed.starts_with('#') {
                continue;
            }
            if let Some((stack, count_str)) = trimmed.rsplit_once(char::is_whitespace) {
                if let Ok(count) = count_str.trim().parse::<i64>() {
                    for frame in stack.split(';') {
                        let f = frame.trim();
                        if !f.is_empty() {
                            *map.entry(f.to_string()).or_insert(0) += count;
                        }
                    }
                }
            }
        }
        map
    };

    let base_map = parse(baseline);
    let curr_map = parse(current);
    let mut keys: Vec<String> = base_map.keys().chain(curr_map.keys()).cloned().collect();
    keys.sort();
    keys.dedup();

    let mut out: Vec<(String, i64, i64, i64)> = keys
        .into_iter()
        .filter_map(|k| {
            let b = *base_map.get(&k).unwrap_or(&0);
            let c = *curr_map.get(&k).unwrap_or(&0);
            let d = c - b;
            if d == 0 {
                None
            } else {
                Some((k, b, c, d))
            }
        })
        .collect();
    out.sort_by(|a, b| b.3.cmp(&a.3));
    Ok(out)
}

#[pymodule]
fn tachyonpulse_diff(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(diff_folded, m)?)?;
    Ok(())
}
