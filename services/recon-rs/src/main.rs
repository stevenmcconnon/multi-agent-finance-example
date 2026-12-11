//! `recon`: one JavaScript Object Notation (JSON) object in on standard input, one out on standard output.
//! Exit 0 when the reconciliation was written (a non-zero `unexplained_cents` is a finding, not a failure);
//! exit 2 on bad arguments or unreadable input, with one line on standard error and nothing on standard output.

mod recon;

use std::io::Write;
use std::process::ExitCode;

const USAGE: &str = "usage: recon < input.json > output.json
Reads {book_opening_cents, bank_opening_cents, book: [...], bank: [...]} and writes the bank reconciliation.
Options: --help, --version";

fn run() -> Result<String, String> {
    let input: recon::Input = serde_json::from_reader(std::io::stdin().lock())
        .map_err(|e| format!("unreadable input: {e}"))?;
    let rec = recon::reconcile(&input)?;
    serde_json::to_string(&rec).map_err(|e| e.to_string())
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let result = match args.iter().map(String::as_str).collect::<Vec<_>>()[..] {
        [] => run(),
        ["--help"] => Ok(USAGE.to_string()),
        ["--version"] => Ok(format!("recon {}", env!("CARGO_PKG_VERSION"))),
        _ => Err(format!("unexpected arguments; {USAGE}").replace('\n', "; ")),
    };
    // Nothing is printed until the whole answer exists, so a failure never leaves half an object behind.
    match result.and_then(|out| writeln!(std::io::stdout(), "{out}").map_err(|e| e.to_string())) {
        Ok(()) => ExitCode::SUCCESS,
        Err(message) => {
            eprintln!("recon: {message}");
            ExitCode::from(2)
        }
    }
}
