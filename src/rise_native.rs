use core::mem::transmute;
use core::ptr::{read_volatile, write_volatile};
use core::sync::atomic::{AtomicU32, Ordering};

use forge::log::prelude::*;

use super::{CACHE_PLAYER, CUR, ENDS, SEQ, TOTAL, VALID, rd32};

// Forge offsets are relative to the main module (Recomp guest +0x200000).
const DRAW_TEXTURE: u32 = 0xa4fc9c;
const SET_TEXTURE_RECT: u32 = 0xa4fb58;
const FIRST_BAND_IMAGE: u32 = 0x5201;
const LIGHT_IMAGE: u32 = 0x5208;
const TIP_IMAGE: u32 = 0x5209;
const RECOVERY_FILL_IMAGE: u32 = 0x520a;
const SHARPEN_ACTION: u16 = 90;

// Matches the cell layout in rise_sharpness_fx.py.
const LIGHT_FRAMES: u32 = 47;
const TIP_FRAMES: u32 = 36;
const FILL_FRAMES: u32 = 24;
const TIP_Y: u32 = 1600;
const FILL_Y: u32 = 1776;

static LIGHT_CELL: AtomicU32 = AtomicU32::new(0);
static TIP_CELL: AtomicU32 = AtomicU32::new(0);
static FILL_STATE: AtomicU32 = AtomicU32::new(0);

#[derive(Clone, Copy)]
struct Clip {
    index: u32,
    age: f32,
}

impl Clip {
    fn start(index: u32) -> Self {
        Self { index, age: 0.0 }
    }

    fn cell(self, count: u32) -> u32 {
        self.index * count + self.age as u32 + 1
    }
}

#[derive(Clone, Copy)]
struct Effects {
    player: u32,
    maximum: u32,
    previous: u32,
    light: Option<Clip>,
    tip: Option<Clip>,
    fill_start: u32,
}

impl Effects {
    const EMPTY: Self = Self {
        player: 0,
        maximum: 0,
        previous: 0,
        light: None,
        tip: None,
        fill_start: 0,
    };
}

// Only the Forge update callback writes this history. The HUD reads the
// published cells so it can render the same state from its draw callback.
static mut EFFECTS: Effects = Effects::EMPTY;

fn advance(clip: Option<Clip>, dt: f32, count: u32) -> Option<Clip> {
    let mut clip = clip?;
    clip.age += dt;
    (clip.age < count as f32).then_some(clip)
}

fn tier(value: u32) -> u32 {
    ENDS.iter()
        .position(|end| value <= end.load(Ordering::Relaxed))
        .unwrap_or(6) as u32
}

pub fn update_effects(dt: f32) {
    let valid = VALID.load(Ordering::Acquire) != 0;
    let player = CACHE_PLAYER.load(Ordering::Relaxed);
    let maximum = TOTAL.load(Ordering::Relaxed);
    let now = CUR.load(Ordering::Relaxed);
    let mut state = unsafe { EFFECTS };
    if !valid || player != state.player || maximum != state.maximum {
        state = if valid {
            Effects {
                player,
                maximum,
                previous: now,
                ..Effects::EMPTY
            }
        } else {
            Effects::EMPTY
        };
    } else {
        // Forge forwards GU time in 60 Hz frames, at either display frame rate.
        let dt = if dt.is_finite() {
            dt.clamp(0.0, 4.0)
        } else {
            0.0
        };
        state.light = advance(state.light, dt, LIGHT_FRAMES);
        state.tip = advance(state.tip, dt, TIP_FRAMES);
        let action = unsafe { read_volatile((player + 0x250a) as *const u16) };
        if now > state.previous && action == SHARPEN_ACTION {
            state.fill_start = state.previous;
            state.light = Some(Clip::start(0));
            state.tip = None;
            info!("[rise-sharp] recovery {} -> {}", state.previous, now);
        } else if now < state.previous {
            let before = tier(state.previous);
            let after = tier(now);
            state.tip = Some(Clip::start(after.min(5)));
            if after < before {
                // Rise has no dedicated purple clip. Use its WHITE_DOWN clip.
                state.light = Some(Clip::start(before.min(5)));
                info!("[rise-sharp] tier down {} -> {}", before, after);
            }
        }
        state.previous = now;
    }
    unsafe { EFFECTS = state };
    LIGHT_CELL.store(
        state.light.map_or(0, |c| c.cell(LIGHT_FRAMES)),
        Ordering::Release,
    );
    TIP_CELL.store(
        state.tip.map_or(0, |c| c.cell(TIP_FRAMES)),
        Ordering::Release,
    );
    let fill = state.light.and_then(|clip| {
        (clip.index == 0 && clip.age < FILL_FRAMES as f32)
            .then_some((state.fill_start << 8) | (clip.age as u32 + 1))
    });
    FILL_STATE.store(fill.unwrap_or(0), Ordering::Release);
}

fn sharpness_band(index: usize) -> Option<(f32, f32)> {
    if VALID.load(Ordering::Acquire) == 0 {
        return None;
    }
    let sequence = SEQ.load(Ordering::Acquire);
    let maximum = TOTAL.load(Ordering::Relaxed);
    let current = CUR.load(Ordering::Relaxed);
    let start = if index == 0 {
        0
    } else {
        ENDS[index - 1].load(Ordering::Relaxed)
    };
    let end = ENDS[index].load(Ordering::Relaxed).min(current);
    if sequence & 1 != 0 || SEQ.load(Ordering::Acquire) != sequence || end <= start || maximum == 0
    {
        return None;
    }
    Some((
        start as f32 / maximum as f32,
        (end - start) as f32 / maximum as f32,
    ))
}

fn rect(x: u32, y: u32, w: u32, h: u32) -> [f32; 4] {
    [x as f32, y as f32, (x + w) as f32, (y + h) as f32]
}

fn light_rect() -> Option<[f32; 4]> {
    let cell = LIGHT_CELL.load(Ordering::Acquire).checked_sub(1)?;
    Some(rect(2 + cell % 8 * 228, 2 + cell / 8 * 44, 224, 40))
}

fn tip_rect() -> Option<[f32; 4]> {
    let cell = TIP_CELL.load(Ordering::Acquire).checked_sub(1)?;
    Some(rect(2 + cell % 72 * 28, TIP_Y + 2 + cell / 72 * 44, 24, 40))
}

unsafe fn set_rect(node: u32, rect: &[f32; 4]) {
    let set: unsafe extern "C" fn(u32, *const f32) =
        unsafe { transmute(forge::mem::text_addr() + SET_TEXTURE_RECT) };
    unsafe { set(node, rect.as_ptr()) };
}

#[forge::hook(offset = 0xa4fc9c)]
fn draw_texture(node: u32, context: u32) {
    let image = unsafe { rd32(node + 0x100) };
    let band = image.wrapping_sub(FIRST_BAND_IMAGE) as usize;
    if band < ENDS.len() {
        let Some((start, scale)) = sharpness_band(band) else {
            return;
        };
        let width = f32::from_bits(unsafe { rd32(node + 0xb4) });
        let (matrix, backup) = unsafe { transform(node, start * width, scale) };
        original!(node, context);
        unsafe { write_volatile(matrix, backup) };
        return;
    }
    if !matches!(image, LIGHT_IMAGE | TIP_IMAGE | RECOVERY_FILL_IMAGE) {
        original!(node, context);
        return;
    }
    let maximum = TOTAL.load(Ordering::Relaxed);
    if VALID.load(Ordering::Acquire) == 0 || maximum == 0 {
        return;
    }
    let current = CUR.load(Ordering::Relaxed);

    let width = f32::from_bits(unsafe { rd32(node + 0xb4) });
    let (cell, shift, scale) = match image {
        LIGHT_IMAGE => (light_rect(), 0.0, 1.0),
        TIP_IMAGE => (
            tip_rect(),
            5.0 * width * current as f32 / maximum as f32,
            1.0,
        ),
        _ => {
            let fill = FILL_STATE.load(Ordering::Acquire);
            let start = fill >> 8;
            if fill == 0 || start >= current {
                return;
            }
            let frame = (fill & 255) - 1;
            (
                Some(rect(frame * 8 + 2, FILL_Y + 2, 4, 4)),
                width * start as f32 / maximum as f32,
                (current - start) as f32 / maximum as f32,
            )
        }
    };
    let Some(cell) = cell else { return };
    unsafe { set_rect(node, &cell) };
    if image == LIGHT_IMAGE {
        original!(node, context);
        return;
    }
    let (matrix, backup) = unsafe { transform(node, shift, scale) };
    original!(node, context);
    unsafe { write_volatile(matrix, backup) };
}

// The native draw copies this affine matrix into the frame's uniforms.
unsafe fn transform(node: u32, shift: f32, scale: f32) -> (*mut [f32; 16], [f32; 16]) {
    let matrix = (node + 0x10) as *mut [f32; 16];
    let original = unsafe { read_volatile(matrix) };
    let mut transformed = original;
    for axis in 0..3 {
        transformed[axis] *= scale;
        transformed[12 + axis] += original[axis] * shift;
    }
    unsafe { write_volatile(matrix, transformed) };
    (matrix, original)
}

#[forge::entry]
fn main() {
    let base = forge::mem::text_addr();
    if base == 0
        || unsafe {
            rd32(base + DRAW_TEXTURE) != 0xe92d47f0 || rd32(base + SET_TEXTURE_RECT) != 0xe92d4010
        }
    {
        error!("[rise-sharp] incompatible native GUI draw entry");
        return;
    }
    forge::install_hook!(base, draw_texture);
    info!("[rise-sharp] native quest HUD and Rise clips loaded");
}
