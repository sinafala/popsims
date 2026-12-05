//! The one error type of the crate.

use std::fmt;
use std::io;
use std::path::{Path, PathBuf};

/// Everything that can stop a run: unreadable files, malformed or invalid input (contract 5.9,
/// 6.4), bad command-line usage or run settings (section 11), and an ID or month that would
/// pass the engine's limits. Each displays as one line. No input makes the library panic.
#[derive(Debug)]
#[non_exhaustive]
pub enum Error {
    /// A file or directory could not be read or written.
    Io {
        /// The file or directory.
        path: PathBuf,
        /// The underlying error.
        source: io::Error,
    },
    /// An input file is malformed: a missing column, a value that does not parse, a wrong row
    /// count, and so on.
    Input {
        /// The file.
        path: PathBuf,
        /// The 1-based line number, when the problem is on one line.
        line: Option<usize>,
        /// What is wrong.
        message: String,
    },
    /// The start state breaks a rule that spans tables (contract 6.4), such as a union without
    /// exactly two partners, or a value is out of range.
    State(String),
    /// A [`Params`](crate::Params) value is out of range or has the wrong shape. Each message
    /// names the field and the table it comes from. (Problems found while reading a parameter
    /// file are [`Error::Input`].)
    Params(String),
    /// The command line or the run settings are invalid.
    Usage(String),
    /// A run would pass one of the engine's limits: a table has no ID left for a new row, or a
    /// month is beyond [`MONTH_LIMIT`](crate::state::MONTH_LIMIT).
    Limit(String),
}

impl Error {
    pub(crate) fn io(path: &Path, source: io::Error) -> Error {
        Error::Io {
            path: path.to_path_buf(),
            source,
        }
    }

    pub(crate) fn input(path: &Path, line: Option<usize>, message: impl Into<String>) -> Error {
        Error::Input {
            path: path.to_path_buf(),
            line,
            message: message.into(),
        }
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Error::Io { path, source } => write!(f, "{}: {source}", path.display()),
            Error::Input {
                path,
                line: Some(line),
                message,
            } => write!(f, "{}, line {line}: {message}", path.display()),
            Error::Input {
                path,
                line: None,
                message,
            } => write!(f, "{}: {message}", path.display()),
            Error::State(message) => write!(f, "invalid start state: {message}"),
            Error::Params(message) => write!(f, "invalid parameters: {message}"),
            Error::Usage(message) | Error::Limit(message) => write!(f, "{message}"),
        }
    }
}

impl std::error::Error for Error {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Error::Io { source, .. } => Some(source),
            _ => None,
        }
    }
}
