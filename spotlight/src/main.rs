mod embed;
mod index;
mod search;
mod store;
use anyhow::{Context, Result, bail};
use clap::{Parser, Subcommand};
use serde::{Deserialize, Serialize};
use std::{
    fs,
    os::unix::fs::{OpenOptionsExt, PermissionsExt},
    path::{Path, PathBuf},
};

#[derive(Parser)]
#[command(version, about = "Lumen — local file and application search")]
struct Cli {
    #[arg(long)]
    state: Option<PathBuf>,
    #[arg(long)]
    config: Option<PathBuf>,
    #[command(subcommand)]
    command: Command,
}
#[derive(Subcommand)]
enum Command {
    /// Refresh metadata/content, then resume pending local embeddings.
    Index {
        #[arg(long, default_value_t = 512)]
        embed_limit: usize,
        #[arg(long)]
        lexical_only: bool,
    },
    /// Return JSON results. --keyword never waits for the GPU.
    Search {
        query: String,
        #[arg(long)]
        keyword: bool,
        #[arg(long, default_value_t = 12)]
        limit: usize,
        #[arg(long, default_value = "all")]
        kind: String,
    },
    Status,
    /// Print the default indexing policy as JSON.
    DefaultConfig,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Config {
    pub roots: Vec<PathBuf>,
    pub exclude: Vec<PathBuf>,
    pub max_files: usize,
    pub max_file_bytes: u64,
    pub max_text_chars: usize,
    pub max_chunks_per_file: usize,
}
impl Default for Config {
    fn default() -> Self {
        let home = PathBuf::from(std::env::var_os("HOME").unwrap_or_default());
        Self {
            roots: vec![
                home.clone(),
                "/usr/share".into(),
                "/usr/local/bin".into(),
                "/usr/local/share".into(),
                "/opt".into(),
                "/etc".into(),
            ],
            exclude: vec![
                home.join("work/home-server"),
                home.join("work/maxcaddy/docs"),
                home.join("work/morpheus-server-toshiba"),
            ],
            max_files: 250_000,
            max_file_bytes: 2 * 1024 * 1024,
            max_text_chars: 32_000,
            max_chunks_per_file: 8,
        }
    }
}
pub fn home() -> PathBuf {
    PathBuf::from(std::env::var_os("HOME").expect("HOME required"))
}
pub fn private_dir(path: &Path) -> Result<()> {
    if path
        .symlink_metadata()
        .is_ok_and(|m| m.file_type().is_symlink())
    {
        bail!("state directory cannot be a symlink");
    }
    fs::create_dir_all(path)?;
    fs::set_permissions(path, fs::Permissions::from_mode(0o700))?;
    Ok(())
}
fn run() -> Result<()> {
    // Restricts SQLite database, WAL, lock, and any future sidecars from creation.
    unsafe {
        libc::umask(0o077);
    }
    let cli = Cli::parse();
    let config_path = cli
        .config
        .unwrap_or_else(|| home().join(".config/lumen-search/config.json"));
    let config: Config = if config_path.exists() {
        serde_json::from_slice(&fs::read(config_path)?)?
    } else {
        Config::default()
    };
    if config.max_files == 0
        || config.max_files > 1_000_000
        || config.max_chunks_per_file > 16
        || config.max_text_chars > 64_000
        || config.max_file_bytes > 8 * 1024 * 1024
    {
        bail!("index bounds refused");
    }
    if matches!(cli.command, Command::DefaultConfig) {
        println!("{}", serde_json::to_string_pretty(&config)?);
        return Ok(());
    }
    let state = cli
        .state
        .unwrap_or_else(|| home().join(".local/share/lumen-search"));
    private_dir(&state)?;
    let db_path = state.join("index.sqlite");
    let db = if db_path.exists() && !matches!(cli.command, Command::Index { .. }) {
        store::read_only(&db_path)?
    } else {
        store::open(&db_path)?
    };
    match cli.command {
        Command::Index {
            embed_limit,
            lexical_only,
        } => {
            let lock = fs::OpenOptions::new()
                .create(true)
                .truncate(false)
                .read(true)
                .write(true)
                .mode(0o600)
                .open(state.join("index.lock"))?;
            if unsafe {
                libc::flock(
                    std::os::fd::AsRawFd::as_raw_fd(&lock),
                    libc::LOCK_EX | libc::LOCK_NB,
                )
            } != 0
            {
                bail!("index refresh already running");
            }
            let report = index::refresh(&db, &config)?;
            let embeddings = if lexical_only {
                serde_json::json!({"mode":"disabled"})
            } else {
                embed::pending(&db, embed_limit.min(4096))?
            };
            println!(
                "{}",
                serde_json::json!({"scan":report,"embeddings":embeddings,"status":store::status(&db)?})
            );
        }
        Command::Search {
            query,
            keyword,
            limit,
            kind,
        } => println!(
            "{}",
            serde_json::to_string(&search::search(
                &db,
                &config,
                &query,
                keyword,
                limit.clamp(1, 50),
                &kind
            )?)?
        ),
        Command::Status => println!("{}", store::status(&db)?),
        Command::DefaultConfig => unreachable!(),
    }
    Ok(())
}
fn main() {
    if let Err(error) = run().context("Lumen") {
        eprintln!("{error:#}");
        std::process::exit(1);
    }
}
