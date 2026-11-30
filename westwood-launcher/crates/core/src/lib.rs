//! Shared core of the Westwood launchers (OpenD2K now, the RA2 / VERA20K profile later):
//! importing data, editing config files without losing anything, describing changes before
//! making them, and launching a game with its output logged.

pub mod fsops;
pub mod ini;
pub mod net;
pub mod plan;
pub mod process;
pub mod steam;
pub mod update;
pub mod xdg;

pub use ini::Ini;
pub use plan::{Change, Plan};
