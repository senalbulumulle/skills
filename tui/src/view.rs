use crossterm::{
    event::{
        self, DisableMouseCapture, EnableMouseCapture, Event, KeyCode, KeyEventKind, KeyModifiers,
        MouseButton, MouseEventKind,
    },
    execute,
    terminal::{self, EnterAlternateScreen, LeaveAlternateScreen},
};
use image::{
    GrayImage,
    imageops::{self, FilterType},
};
use ratatui::{
    Frame, Terminal,
    backend::CrosstermBackend,
    buffer::Buffer,
    layout::Rect,
    style::{Color, Style},
    widgets::{Block, Clear},
};
use std::{
    collections::VecDeque,
    fs::File,
    io::{self, BufRead, BufReader},
    path::Path,
    time::{Duration, Instant},
};

const INK: Color = Color::Rgb(15, 5, 21);
const PEARL: Color = Color::Rgb(250, 247, 231);
const LILAC: Color = Color::Rgb(204, 166, 245);
const MUTED: Color = Color::Rgb(168, 133, 183);
const DOTS: [[u8; 4]; 2] = [[1, 2, 4, 64], [8, 16, 32, 128]];

struct Artwork {
    silk: GrayImage,
    title: GrayImage,
}

impl Artwork {
    fn load() -> Self {
        let mut source =
            image::load_from_memory(include_bytes!("../../docs/concepts/hybrid-task.png"))
                .expect("embedded HYBRID artwork")
                .into_luma8();
        let title = imageops::crop_imm(&source, 422, 95, 832, 82).to_image();
        // These regions contain the reference's foreground UI. The terminal draws
        // them at its own resolution, leaving the surrounding silk free to move.
        for (x, y, w, h) in [
            (420, 93, 837, 85),
            (673, 301, 321, 327),
            (697, 656, 279, 65),
            (24, 879, 295, 39),
        ] {
            for row in y..y + h {
                for col in x..x + w {
                    source.put_pixel(col, row, image::Luma([9]));
                }
            }
        }
        Self {
            silk: imageops::resize(&source, 256, 144, FilterType::Triangle),
            title,
        }
    }

    fn paint(&self, b: &mut Buffer, a: Rect, time: f64) {
        if a.is_empty() {
            return;
        }
        for y in 0..a.height {
            let v = f64::from(y) / f64::from(a.height);
            let wave = (v * 6.5 + time * 0.38).sin() * 0.017;
            for x in 0..a.width {
                let u = f64::from(x) / f64::from(a.width);
                let sx = ((u + wave).clamp(0., 1.) * 255.) as u32;
                let sy = ((v + (u * 6. + time * 0.31).sin() * 0.022).clamp(0., 1.) * 143.) as u32;
                let l = self.silk[(sx, sy)][0];
                let d = l.saturating_sub(9);
                let ch = match d {
                    0..=2 => ' ',
                    3..=6 => '·',
                    7..=13 => '⠂',
                    14..=22 => '⠢',
                    23..=33 => '⡕',
                    34..=46 => '⣿',
                    _ => '▓',
                };
                let c = d.saturating_mul(2);
                b[(x, y)].set_char(ch).set_bg(INK).set_fg(Color::Rgb(
                    42u8.saturating_add(c),
                    18u8.saturating_add(c / 2),
                    52u8.saturating_add(c),
                ));
            }
        }
        let w = (a.width / 2).max(1);
        let h = (a.height / 12).max(1);
        let top = a.height / 10;
        if h < 2 || w < 22 {
            center(b, a.width, top, "H Y B R I D", PEARL, INK);
            return;
        }
        for row in 0..h {
            for col in 0..w {
                let mut mask = 0;
                for (dx, bits) in DOTS.iter().enumerate() {
                    for (dy, bit) in bits.iter().enumerate() {
                        let px = (u32::from(col) * 2 + dx as u32) * self.title.width()
                            / u32::from(2 * w);
                        let py = (u32::from(row) * 4 + dy as u32) * self.title.height()
                            / u32::from(4 * h);
                        if self.title[(px, py)][0] > 140 {
                            mask |= bit;
                        }
                    }
                }
                if mask != 0 {
                    b[((a.width - w) / 2 + col, top + row)]
                        .set_char(braille(mask))
                        .set_fg(PEARL);
                }
            }
        }
    }
}
fn braille(bits: u8) -> char {
    char::from_u32(0x2800 + u32::from(bits)).unwrap()
}
fn center(b: &mut Buffer, w: u16, y: u16, text: &str, fg: Color, bg: Color) {
    if y < b.area.height {
        b.set_stringn(
            w.saturating_sub(text.chars().count() as u16) / 2,
            y,
            text,
            w as usize,
            Style::default().fg(fg).bg(bg),
        );
    }
}
fn button(a: Rect) -> Rect {
    let w = 18.min(a.width);
    Rect::new(
        (a.width - w) / 2,
        (u32::from(a.height) * 72 / 100) as u16,
        w,
        1,
    )
}
fn ring(b: &mut Buffer, a: Rect, time: f64, aspect: f64) {
    let ry = (f64::from(a.height) * 0.164)
        .min(f64::from(a.width) * 0.38 / aspect)
        .max(1.);
    let rx = ry * aspect;
    let cx = f64::from(a.width) / 2.;
    let cy = f64::from(a.height) * 0.497;
    for y in (cy - ry - 1.).max(0.) as u16..((cy + ry + 2.) as u16).min(a.height) {
        for x in (cx - rx - 1.).max(0.) as u16..((cx + rx + 2.) as u16).min(a.width) {
            let mut bits = 0;
            for (dx, col) in DOTS.iter().enumerate() {
                for (dy, bit) in col.iter().enumerate() {
                    let u = (f64::from(x) + (dx as f64 + 0.5) / 2. - cx) / rx;
                    let v = (f64::from(y) + (dy as f64 + 0.5) / 4. - cy) / ry;
                    if (u.hypot(v) - 1.).abs() * ry < 0.26 {
                        bits |= bit;
                    }
                }
            }
            if bits != 0 {
                let angle = ((f64::from(y) + 0.5 - cy) / ry).atan2((f64::from(x) + 0.5 - cx) / rx);
                let age = (time * 2. - 0.8 - angle).rem_euclid(std::f64::consts::TAU);
                let k = (1. - age / std::f64::consts::TAU).powi(3);
                b[(x, y)].set_char(braille(bits)).set_fg(Color::Rgb(
                    (67. + 182. * k) as u8,
                    (40. + 207. * k) as u8,
                    (78. + 158. * k) as u8,
                ));
            }
        }
    }
}
fn draw(
    f: &mut Frame,
    art: &Artwork,
    elapsed: f64,
    aspect: f64,
    logs: &VecDeque<String>,
    details: bool,
) {
    let a = f.area();
    if a.is_empty() {
        return;
    }
    art.paint(f.buffer_mut(), a, elapsed);
    if details {
        let pad = if a.width > 45 { a.width / 9 } else { 0 };
        let top = if a.height > 12 { a.height / 4 } else { 0 };
        let panel = Rect::new(
            pad,
            top,
            a.width - 2 * pad,
            a.height.saturating_sub(top + a.height / 5).max(1),
        );
        f.render_widget(Clear, panel);
        let block = Block::bordered().style(Style::default().bg(INK).fg(LILAC));
        let mut inside = block.inner(panel);
        f.render_widget(block, panel);
        if inside.height >= 4 && inside.width >= 20 {
            let header = inside.y;
            let b = f.buffer_mut();
            b.set_string(
                inside.x + 1,
                header,
                "Live logs",
                Style::default().fg(PEARL),
            );
            b.set_string(
                inside.right() - 10,
                header,
                "⠿ Running",
                Style::default().fg(PEARL),
            );
            for x in inside.x..inside.right() {
                b[(x, header + 1)].set_char('─').set_fg(LILAC);
            }
            inside.y += 2;
            inside.height -= 2;
        }
        let margin = u16::from(inside.width > 32);
        let stride = if inside.height >= 14 && logs.len() < 8 {
            2
        } else {
            1
        };
        let h = inside.height.saturating_sub(1) / stride;
        for (i, line) in logs
            .iter()
            .skip(logs.len().saturating_sub(h as usize))
            .enumerate()
        {
            let x = inside.x + margin;
            let y = inside.y + i as u16 * stride;
            let width = inside.width.saturating_sub(margin * 2) as usize;
            if let Some((stamp, msg)) = line.split_once(' ') {
                f.buffer_mut()
                    .set_stringn(x, y, stamp, width, Style::default().fg(LILAC));
                if width > 10 {
                    f.buffer_mut().set_stringn(
                        x + 10,
                        y,
                        msg.trim_start(),
                        width - 10,
                        Style::default().fg(PEARL),
                    );
                }
            }
        }
        if inside.height > 0 && inside.width > margin && ((elapsed * 2.) as u64).is_multiple_of(2) {
            f.buffer_mut()[(
                inside.x + margin,
                inside.y + stride * h.min(logs.len() as u16),
            )]
                .set_char('▌')
                .set_fg(LILAC);
        }
    } else {
        ring(f.buffer_mut(), a, elapsed, aspect);
        let p = button(a);
        center(
            f.buffer_mut(),
            a.width,
            p.y,
            "   More Details   ",
            INK,
            LILAC,
        );
    }
    let footer = if details {
        "Esc  back"
    } else {
        "Esc  return to Codex   Enter  open details"
    };
    f.buffer_mut().set_stringn(
        0,
        a.height - 1,
        footer,
        a.width as usize,
        Style::default().fg(MUTED).bg(INK),
    );
    if details && a.width > 51 {
        let msg = "Returns to Codex when complete";
        f.buffer_mut().set_string(
            a.width - msg.len() as u16,
            a.height - 1,
            msg,
            Style::default().fg(MUTED).bg(INK),
        );
    }
}

pub fn show(path: &Path, watch_owner: bool) -> io::Result<()> {
    let mut reader = BufReader::new(File::open(path)?);
    let art = Artwork::load();
    terminal::enable_raw_mode()?;
    struct Restore;
    impl Drop for Restore {
        fn drop(&mut self) {
            let _ = execute!(
                io::stdout(),
                DisableMouseCapture,
                LeaveAlternateScreen,
                crossterm::cursor::Show
            );
            let _ = terminal::disable_raw_mode();
        }
    }
    let _restore = Restore;
    execute!(io::stdout(), EnterAlternateScreen, EnableMouseCapture)?;
    let mut screen = Terminal::new(CrosstermBackend::new(io::stdout()))?;
    let mut details = false;
    let mut logs = VecDeque::new();
    let mut line = String::new();
    let start = Instant::now();
    while path.exists() {
        if watch_owner {
            match reader.get_ref().try_lock_shared() {
                Ok(()) => break,
                Err(std::fs::TryLockError::WouldBlock) => {}
                Err(std::fs::TryLockError::Error(err)) => return Err(err),
            }
        }
        while reader.read_line(&mut line)? > 0 {
            if !line.ends_with('\n') {
                break;
            }
            if logs.len() == 256 {
                logs.pop_front();
            }
            logs.push_back(line.trim_end().to_owned());
            line.clear();
        }
        let aspect = terminal::window_size()
            .ok()
            .filter(|s| s.width > 0 && s.height > 0 && s.rows > 0 && s.columns > 0)
            .map(|s| {
                (f64::from(s.height) * f64::from(s.columns)
                    / (f64::from(s.width) * f64::from(s.rows)))
                .clamp(1., 3.)
            })
            .unwrap_or(2.);
        screen.draw(|f| {
            draw(
                f,
                &art,
                start.elapsed().as_secs_f64(),
                aspect,
                &logs,
                details,
            )
        })?;
        if event::poll(Duration::from_millis(80))? {
            match event::read()? {
                Event::Key(k) if k.kind == KeyEventKind::Press => match k.code {
                    KeyCode::Enter => details = true,
                    KeyCode::Esc if details => details = false,
                    KeyCode::Esc => break,
                    KeyCode::Char('c') if k.modifiers.contains(KeyModifiers::CONTROL) => break,
                    _ => {}
                },
                Event::Mouse(m)
                    if !details && m.kind == MouseEventKind::Down(MouseButton::Left) =>
                {
                    let size = screen.size()?;
                    let rect = button(Rect::new(0, 0, size.width, size.height));
                    if m.row == rect.y && (rect.x..rect.right()).contains(&m.column) {
                        details = true;
                    }
                }
                _ => {}
            }
        }
    }
    Ok(())
}
