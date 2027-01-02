//! 操控联调：control <cua-driver> <home> <应用名> <bundle id> <.app 路径>。只用于开发联调。
use serde_json::json;
use visitor_helper_lib::core::cua::{AppPick, Cua};

fn main() {
    let a: Vec<String> = std::env::args().collect();
    let mut c = Cua::new(a[1].clone().into(), a[2].clone().into());
    let pick = AppPick { name: a[3].clone(), id: a[4].clone(), path: a[5].clone() };
    c.start_desktop(vec![pick], c.killer.epoch()).expect("开启操控");
    println!("APPS {}", c.list());
    let look = c.look(&a[3], 0, "", true).expect("look");
    let tree = look["tree"].as_str().unwrap().to_string();
    println!("LOOK image={} \n{}", look["image"].as_str().map(|s| s.len()).unwrap_or(0), tree.chars().take(1500).collect::<String>());
    let tok = |tree: &str, needle: &str| tree.lines().find(|l| l.contains(needle)).and_then(|l| l.split('[').nth(1)).and_then(|s| s.split(']').next()).map(String::from);
    let find = |needle: &str| tok(&tree, needle);
    if let Some(t) = find("AddOne") { println!("CLICK {t} -> {:?}", c.act(&json!({"app": a[3], "action": "click", "element": t}))); }
    let look = c.look(&a[3], 0, "", false).unwrap();
    let tree2 = look["tree"].as_str().unwrap().to_string();
    if let Some(t) = tok(&tree2, "input") {
        println!("TYPE {t} -> {:?}", c.act(&json!({"app": a[3], "action": "type", "element": t, "text": "hi 你好"})));
    }
    let add = tok(&tree2, "AddOne").unwrap();
    println!("LABEL {add} = {:?}", c.label_of(&json!({"element": add})));
    println!("OUTSIDE -> {:?}", c.look("Finder", 0, "", false).err());
    println!("WEB open -> {}", c.web_act(&json!({"action": "open", "url": "https://example.com/"}), c.killer.epoch()).map(|v| v.to_string().chars().take(400).collect::<String>()).unwrap_or_else(|e| e));
    c.stop();
    println!("STOPPED");
}
