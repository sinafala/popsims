//! The small CSV dialect of the contract (5.1, 10.1): a header line, comma-separated fields,
//! `\n` line ends, no quoting, integers in plain decimal, Null as the empty field.

use std::fs;
use std::path::{Path, PathBuf};

use crate::error::Error;

/// A CSV file read into memory.
pub(crate) struct CsvFile {
    path: PathBuf,
    text: String,
}

/// One data line: its 1-based line number and its fields.
pub(crate) struct Row<'a> {
    pub line: usize,
    pub fields: Vec<&'a str>,
}

/// A parsed file: the header's fields and the data rows, each with as many fields as the header.
pub(crate) struct Parsed<'a> {
    pub path: &'a Path,
    pub header: Vec<&'a str>,
    pub rows: Vec<Row<'a>>,
}

/// The bytes of the file at `path`, read in chunks. Not `fs::read`, which sizes its buffer from
/// the file's metadata: under Emscripten (the browser build) that size can be wrong, and the
/// allocation then fails with "out of memory".
pub(crate) fn read_file(path: &Path) -> std::io::Result<Vec<u8>> {
    use std::io::Read;
    let mut file = fs::File::open(path)?;
    let mut out = Vec::new();
    let mut chunk = vec![0u8; 1 << 16];
    loop {
        let n = file.read(&mut chunk)?;
        if n == 0 {
            return Ok(out);
        }
        out.extend_from_slice(&chunk[..n]);
    }
}

impl CsvFile {
    /// Reads `path` whole.
    pub fn read(path: &Path) -> Result<CsvFile, Error> {
        let bytes = read_file(path).map_err(|e| Error::io(path, e))?;
        let text = String::from_utf8(bytes)
            .map_err(|_| Error::input(path, None, "is not ASCII (or UTF-8) text"))?;
        Ok(CsvFile {
            path: path.to_path_buf(),
            text,
        })
    }

    /// Splits the text into the header and rows. A final `\n` is optional; `\r` is an error.
    pub fn parse(&self) -> Result<Parsed<'_>, Error> {
        let path = self.path.as_path();
        let body = self.text.strip_suffix('\n').unwrap_or(&self.text);
        if body.is_empty() {
            return Err(Error::input(path, None, "is empty (no header line)"));
        }
        let mut lines = body.split('\n').enumerate();
        let (_, first) = lines.next().unwrap_or((0, ""));
        if first.contains('\r') {
            return Err(Error::input(path, Some(1), CR_MESSAGE));
        }
        let header: Vec<&str> = first.split(',').collect();
        let mut rows = Vec::new();
        for (i, text) in lines {
            let line = i + 1;
            if text.contains('\r') {
                return Err(Error::input(path, Some(line), CR_MESSAGE));
            }
            let fields: Vec<&str> = text.split(',').collect();
            if fields.len() != header.len() {
                return Err(Error::input(
                    path,
                    Some(line),
                    format!(
                        "has {} fields; the header has {}",
                        fields.len(),
                        header.len()
                    ),
                ));
            }
            rows.push(Row { line, fields });
        }
        Ok(Parsed { path, header, rows })
    }
}

const CR_MESSAGE: &str = "contains a carriage return; line ends must be \\n alone";

impl Parsed<'_> {
    /// An input error at `line` of this file.
    pub fn error(&self, line: Option<usize>, message: impl Into<String>) -> Error {
        Error::input(self.path, line, message)
    }

    /// Fails unless the header is exactly `expected`.
    pub fn expect_header(&self, expected: &[&str]) -> Result<(), Error> {
        if self.header == expected {
            Ok(())
        } else {
            Err(self.error(
                Some(1),
                format!(
                    "header is `{}`; expected `{}`",
                    self.header.join(","),
                    expected.join(",")
                ),
            ))
        }
    }

    /// The position of the column headed `name`.
    pub fn column(&self, name: &str) -> Result<usize, Error> {
        self.header
            .iter()
            .position(|h| *h == name)
            .ok_or_else(|| self.error(Some(1), format!("has no column `{name}`")))
    }

    /// The field at `col` as a real.
    pub fn real(&self, row: &Row<'_>, col: usize) -> Result<f64, Error> {
        let s = row.fields[col];
        parse_real(s).ok_or_else(|| {
            self.error(
                Some(row.line),
                format!("`{}` is `{s}`, not a finite number", self.header[col]),
            )
        })
    }

    /// The field at `col` as an integer, or `None` if it is empty (Null).
    pub fn opt_int(&self, row: &Row<'_>, col: usize) -> Result<Option<i64>, Error> {
        let s = row.fields[col];
        if s.is_empty() {
            return Ok(None);
        }
        parse_int(s).map(Some).ok_or_else(|| {
            self.error(
                Some(row.line),
                format!("`{}` is `{s}`, not an integer", self.header[col]),
            )
        })
    }

    /// The field at `col` as an integer that must not be Null.
    pub fn int(&self, row: &Row<'_>, col: usize) -> Result<i64, Error> {
        self.opt_int(row, col)?.ok_or_else(|| {
            self.error(
                Some(row.line),
                format!("`{}` is empty; it must not be Null", self.header[col]),
            )
        })
    }
}

/// A decimal integer: an optional `-`, then one or more ASCII digits, within the i64 range.
pub(crate) fn parse_int(s: &str) -> Option<i64> {
    let digits = s.strip_prefix('-').unwrap_or(s);
    if digits.is_empty() || !digits.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    s.parse().ok()
}

/// A real, parsed to the nearest double (round to nearest, ties to even; contract section 4).
/// Infinities and NaN are refused.
pub(crate) fn parse_real(s: &str) -> Option<f64> {
    s.parse::<f64>().ok().filter(|x| x.is_finite())
}

/// Appends `v` in plain decimal: no leading zeros, a leading `-` if negative.
pub(crate) fn push_int(out: &mut Vec<u8>, v: i64) {
    let mut digits = [0u8; 20];
    let mut i = digits.len();
    let mut n = v.unsigned_abs();
    loop {
        i -= 1;
        digits[i] = b'0' + (n % 10) as u8;
        n /= 10;
        if n == 0 {
            break;
        }
    }
    if v < 0 {
        out.push(b'-');
    }
    out.extend_from_slice(&digits[i..]);
}

/// Appends one CSV line of integer-or-Null fields, with its `\n`.
pub(crate) fn push_row(out: &mut Vec<u8>, fields: &[Option<i64>]) {
    for (i, field) in fields.iter().enumerate() {
        if i > 0 {
            out.push(b',');
        }
        if let Some(v) = field {
            push_int(out, *v);
        }
    }
    out.push(b'\n');
}

/// Appends a header line, with its `\n`.
pub(crate) fn push_header(out: &mut Vec<u8>, names: &[&str]) {
    out.extend_from_slice(names.join(",").as_bytes());
    out.push(b'\n');
}

/// Writes `bytes` to `path`, replacing any file there.
pub(crate) fn write_file(path: &Path, bytes: &[u8]) -> Result<(), Error> {
    fs::write(path, bytes).map_err(|e| Error::io(path, e))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn integers_parse_strictly() {
        assert_eq!(parse_int("0"), Some(0));
        assert_eq!(parse_int("-17"), Some(-17));
        assert_eq!(parse_int("007"), Some(7));
        assert_eq!(parse_int("9223372036854775807"), Some(i64::MAX));
        for bad in [
            "",
            "-",
            "+1",
            "1.0",
            " 1",
            "1 ",
            "1e3",
            "9223372036854775808",
        ] {
            assert_eq!(parse_int(bad), None, "{bad:?}");
        }
    }

    #[test]
    fn reals_round_to_nearest() {
        assert_eq!(parse_real("0.33000001"), Some(0.33000001));
        assert_eq!(parse_real("1e-05"), Some(1e-5));
        assert_eq!(parse_real("inf"), None);
        assert_eq!(parse_real("NaN"), None);
        assert_eq!(parse_real(""), None);
    }

    #[test]
    fn integers_format_plainly() {
        let mut out = Vec::new();
        for v in [0, 7, -7, 1800, i64::MIN, i64::MAX] {
            push_int(&mut out, v);
            out.push(b' ');
        }
        assert_eq!(
            String::from_utf8(out).unwrap(),
            "0 7 -7 1800 -9223372036854775808 9223372036854775807 "
        );
        let mut row = Vec::new();
        push_row(&mut row, &[Some(1), None, None, Some(-2), None]);
        assert_eq!(row, b"1,,,-2,\n");
    }
}
