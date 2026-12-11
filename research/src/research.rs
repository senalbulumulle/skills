use scraper::{ElementRef, Html, Selector};
use serde_json::{Value, json};
use std::time::Duration;
use url::Url;

type Result<T> = std::result::Result<T, String>;

fn page(url: Url) -> Result<String> {
    let agent: ureq::Agent = ureq::Agent::config_builder()
        .timeout_global(Some(Duration::from_secs(12)))
        .max_redirects(0)
        .user_agent("hybrid-research/0.1")
        .build()
        .into();
    let mut response = agent.get(url.as_str()).call().map_err(|e| e.to_string())?;
    if !response.status().is_success() {
        return Err(format!("provider returned {}", response.status()));
    }
    response
        .body_mut()
        .with_config()
        .limit(2_000_000)
        .read_to_string()
        .map_err(|e| e.to_string())
}

fn plain(element: ElementRef<'_>) -> String {
    element
        .text()
        .collect::<String>()
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
}

fn results_ddg(html: &str, limit: usize) -> Result<Vec<Value>> {
    let doc = Html::parse_document(html);
    let row = Selector::parse(".result").unwrap();
    let title = Selector::parse("a.result__a").unwrap();
    let snippet = Selector::parse(".result__snippet").unwrap();
    let base = Url::parse("https://html.duckduckgo.com").unwrap();
    let mut hits = Vec::new();
    for result in doc.select(&row) {
        let Some(link) = result.select(&title).next() else {
            continue;
        };
        let Some(mut url) = link.attr("href").and_then(|h| base.join(h).ok()) else {
            continue;
        };
        if matches!(
            url.host_str(),
            Some("duckduckgo.com" | "html.duckduckgo.com")
        ) && url.path() == "/l/"
        {
            let Some(dest) = url
                .query_pairs()
                .find(|(k, _)| k == "uddg")
                .and_then(|(_, v)| Url::parse(&v).ok())
            else {
                continue;
            };
            url = dest;
        }
        if matches!(url.scheme(), "https" | "http") {
            hits.push(json!({"title":plain(link),"url":url.as_str(),"snippet":result.select(&snippet).next().map(plain)}));
        }
        if hits.len() == limit {
            break;
        }
    }
    if hits.is_empty()
        && doc
            .select(&Selector::parse(".no-results").unwrap())
            .next()
            .is_none()
    {
        return Err("DuckDuckGo returned a challenge or an unrecognized results page".into());
    }
    Ok(hits)
}

fn wikipedia(query: &str, limit: usize) -> Result<Vec<Value>> {
    let mut url = Url::parse("https://en.wikipedia.org/w/api.php").unwrap();
    url.query_pairs_mut().extend_pairs([
        ("action", "query"),
        ("list", "search"),
        ("format", "json"),
        ("srsearch", query),
        ("srlimit", &limit.to_string()),
    ]);
    let data: Value = serde_json::from_str(&page(url)?).map_err(|e| e.to_string())?;
    let rows = data["query"]["search"]
        .as_array()
        .ok_or("invalid Wikipedia response")?;
    Ok(rows.iter().filter_map(|r| Some(json!({
        "title":r["title"].as_str()?, "url":format!("https://en.wikipedia.org/?curid={}",r["pageid"].as_u64()?),
        "snippet":plain(Html::parse_fragment(r["snippet"].as_str()?).root_element())
    }))).take(limit).collect())
}

pub fn search(query: &str, provider: &str, limit: usize) -> Result<Value> {
    if query.trim().is_empty() || query.chars().count() > 512 || !(1..=10).contains(&limit) {
        return Err("expected a query of 1–512 characters and a limit of 1–10".into());
    }
    let mut notice = None;
    let (source, hits) = match provider {
        "auto" | "duckduckgo" => {
            let mut url = Url::parse("https://html.duckduckgo.com/html/").unwrap();
            url.query_pairs_mut().append_pair("q", query);
            match page(url).and_then(|h| results_ddg(&h, limit)) {
                Ok(hits) => ("duckduckgo", hits),
                Err(e) if provider == "auto" => {
                    notice = Some(format!("DuckDuckGo unavailable: {e}"));
                    (
                        "wikipedia",
                        wikipedia(query, limit)
                            .map_err(|w| format!("DuckDuckGo: {e}. Wikipedia: {w}"))?,
                    )
                }
                Err(e) => return Err(e),
            }
        }
        "wikipedia" => ("wikipedia", wikipedia(query, limit)?),
        _ => return Err("unknown search provider".into()),
    };
    Ok(json!({"provider":source,"query":query,"results":hits,"notice":notice}))
}

pub fn advisory(input: &str) -> Result<Value> {
    let id = input.to_ascii_uppercase();
    let parts: Vec<_> = id.split('-').collect();
    if !matches!(parts.as_slice(), ["CVE",y,n] if y.len()==4 && (4..=19).contains(&n.len()) && y.bytes().chain(n.bytes()).all(|b| b.is_ascii_digit()))
    {
        return Err("expected a CVE identifier such as CVE-2022-37434".into());
    }
    let url = format!("https://cveawg.mitre.org/api/cve/{id}");
    let data: Value =
        serde_json::from_str(&page(Url::parse(&url).unwrap())?).map_err(|e| e.to_string())?;
    if data["cveMetadata"]["cveId"] != id {
        return Err("unexpected CVE record".into());
    }
    let c = &data["containers"]["cna"];
    let refs: Vec<_> = c["references"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|r| {
            let tags = &r["tags"];
            tags.as_array().is_some_and(|t| {
                t.iter().any(|v| v == "patch" || v == "vendor-advisory")
                    && !t.iter().any(|v| v == "exploit")
            })
        })
        .take(20)
        .collect();
    Ok(
        json!({"source":url,"id":id,"state":data["cveMetadata"]["state"],"updated":data["cveMetadata"]["dateUpdated"],"descriptions":c["descriptions"],"rejectedReasons":c["rejectedReasons"],"affected":c["affected"],"weaknesses":c["problemTypes"],"solutions":c["solutions"],"references":refs}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn search_html() {
        let html = r#"<div class="result"><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2F">Rust &amp; C</a><span class="result__snippet">ABI</span></div>"#;
        let hits = results_ddg(html, 1).unwrap();
        assert_eq!(
            hits[0],
            json!({"title":"Rust & C","url":"https://example.org/","snippet":"ABI"})
        );
        assert!(results_ddg("challenge", 1).is_err());
        assert!(
            results_ddg("<div class=no-results></div>", 1)
                .unwrap()
                .is_empty()
        );
    }
}
