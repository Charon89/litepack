//! The user-visible strings, one table for the page and the native dialogs
//! (`apps/gui/strings/en.json`, `docs/notes/e5-design.md` section 5). The page receives the
//! table from `startup` (its CSP allows no fetch of its own files).

use std::collections::BTreeMap;
use std::sync::OnceLock;

/// The English table, as shipped.
pub const EN: &str = include_str!("../../../apps/gui/strings/en.json");

/// The table, parsed.
pub fn table() -> &'static BTreeMap<String, String> {
    static T: OnceLock<BTreeMap<String, String>> = OnceLock::new();
    T.get_or_init(|| serde_json::from_str(EN).unwrap_or_default())
}

/// The string `key`, or the key itself when missing (a test keeps the table complete).
pub fn get(key: &str) -> &str {
    table().get(key).map_or(key, String::as_str)
}

/// The native password dialog's texts; `confirm` asks twice (creating an archive).
pub fn password_texts(confirm: bool) -> lpk_gui_sys::PasswordTexts {
    lpk_gui_sys::PasswordTexts {
        title: get("password.title").to_string(),
        prompt: get("password.prompt").to_string(),
        confirm: confirm.then(|| get("password.confirm").to_string()),
        ok: get("password.ok").to_string(),
        cancel: get("password.cancel").to_string(),
        mismatch: get("password.mismatch").to_string(),
    }
}

/// The rollback confirmation's title and text (a native box, `lpk_gui_sys::confirm`).
pub fn rollback_texts() -> (&'static str, &'static str) {
    (get("rollback.title"), get("rollback.text"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_table_parses_and_is_flat() {
        let v: serde_json::Value = serde_json::from_str(EN).unwrap();
        let m = v.as_object().unwrap();
        assert!(!m.is_empty());
        assert!(m.values().all(serde_json::Value::is_string));
        assert_eq!(table().len(), m.len());
        assert_eq!(get("app.title"), "LitePack");
    }

    /// Every object key met while parsing, at any level; `dups` collects repeats.
    struct Keys<'a>(&'a std::cell::RefCell<Vec<String>>);

    impl<'de> serde::de::DeserializeSeed<'de> for Keys<'_> {
        type Value = ();
        fn deserialize<D: serde::Deserializer<'de>>(self, d: D) -> Result<(), D::Error> {
            d.deserialize_any(self)
        }
    }

    impl<'de> serde::de::Visitor<'de> for Keys<'_> {
        type Value = ();
        fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
            f.write_str("any JSON value")
        }
        fn visit_bool<E>(self, _: bool) -> Result<(), E> {
            Ok(())
        }
        fn visit_i64<E>(self, _: i64) -> Result<(), E> {
            Ok(())
        }
        fn visit_u64<E>(self, _: u64) -> Result<(), E> {
            Ok(())
        }
        fn visit_f64<E>(self, _: f64) -> Result<(), E> {
            Ok(())
        }
        fn visit_str<E>(self, _: &str) -> Result<(), E> {
            Ok(())
        }
        fn visit_unit<E>(self) -> Result<(), E> {
            Ok(())
        }
        fn visit_seq<A: serde::de::SeqAccess<'de>>(self, mut a: A) -> Result<(), A::Error> {
            while a.next_element_seed(Keys(self.0))?.is_some() {}
            Ok(())
        }
        fn visit_map<A: serde::de::MapAccess<'de>>(self, mut a: A) -> Result<(), A::Error> {
            let mut seen = std::collections::BTreeSet::new();
            while let Some(k) = a.next_key::<String>()? {
                if !seen.insert(k.clone()) {
                    self.0.borrow_mut().push(k);
                }
                a.next_value_seed(Keys(self.0))?;
            }
            Ok(())
        }
    }

    #[test]
    fn no_key_is_defined_twice() {
        let dups = std::cell::RefCell::new(Vec::new());
        let mut de = serde_json::Deserializer::from_str(EN);
        serde::de::DeserializeSeed::deserialize(Keys(&dups), &mut de).unwrap();
        de.end().unwrap();
        let dups = dups.into_inner();
        assert!(dups.is_empty(), "duplicate keys in en.json: {dups:?}");
    }
}
