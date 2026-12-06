//! WebAssembly interface for the offline FIDE dead-position and timeout checks.
use chasolver::{winnability, Winnability};
use chess::{Board, Color};
use std::str::FromStr;

const CAPACITY: usize = 128;
static mut FEN: [u8; CAPACITY] = [0; CAPACITY];

#[no_mangle]
pub extern "C" fn fen_ptr() -> *mut u8 {
    std::ptr::addr_of_mut!(FEN).cast()
}

/// Return 1 for a proved mating sequence, 0 for proved impossibility, -1 if unresolved.
#[no_mangle]
pub extern "C" fn can_mate(length: usize, white: bool) -> i32 {
    if length == 0 || length > CAPACITY {
        return -1;
    }
    // The synchronous host call writes a single FEN into this fixed-size buffer.
    let bytes = unsafe { std::slice::from_raw_parts(fen_ptr(), length) };
    let Some(board) = std::str::from_utf8(bytes).ok().and_then(|s| Board::from_str(s).ok()) else {
        return -1;
    };
    match winnability(&board, if white { Color::White } else { Color::Black }) {
        Some(Winnability::Winnable { .. }) => 1,
        Some(Winnability::Unwinnable) => 0,
        None => -1,
    }
}
