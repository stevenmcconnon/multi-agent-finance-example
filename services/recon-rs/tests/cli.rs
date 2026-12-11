//! Runs the built `recon` binary the way a caller does: bytes in on standard input, exit code and bytes out.

use std::io::Write;
use std::process::{Command, Output, Stdio};

fn recon(args: &[&str], stdin: &str) -> Output {
    let mut child = Command::new(env!("CARGO_BIN_EXE_recon"))
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(stdin.as_bytes())
        .unwrap();
    child.wait_with_output().unwrap()
}

#[test]
fn demo_month_equals_the_python_reference_output() {
    let out = recon(&[], include_str!("fixtures/demo_month.json"));
    assert_eq!(out.status.code(), Some(0));
    assert!(out.stdout.ends_with(b"\n"));
    let got: serde_json::Value = serde_json::from_slice(&out.stdout).unwrap();
    let want: serde_json::Value =
        serde_json::from_str(include_str!("fixtures/demo_month.expected.json")).unwrap();
    assert_eq!(got, want);
}

#[test]
fn bad_input_and_bad_arguments_exit_2_with_one_line_and_no_output() {
    let bad_date = r#"{"book_opening_cents":0,"bank_opening_cents":0,"book":[{"date":"11/03/2026","amount_cents":1}],"bank":[]}"#;
    let overflow = r#"{"book_opening_cents":9223372036854775807,"bank_opening_cents":0,"book":[{"date":"2026-11-03","amount_cents":1}],"bank":[]}"#;
    for (args, stdin) in [
        (&[][..], "not json"),
        (&[], "{}"),
        (&[], bad_date),
        (&[], overflow),
        (&["--fast"], ""),
    ] {
        let out = recon(args, stdin);
        assert_eq!(out.status.code(), Some(2), "{stdin}");
        assert!(out.stdout.is_empty(), "{stdin}");
        assert_eq!(
            String::from_utf8(out.stderr)
                .unwrap()
                .trim_end()
                .lines()
                .count(),
            1,
            "{stdin}"
        );
    }
}
