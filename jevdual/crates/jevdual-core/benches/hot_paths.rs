//! Criterion benches for the native hot paths. Each port adds a group here that
//! runs on inputs shaped like the recorded fixtures (the Python-side benches in
//! `tests/bench/` measure the same ports through the adapter, which is what
//! production pays).

use criterion::{Criterion, criterion_group, criterion_main};
use footwork_contracts::{ExternalRecorderBytes, TakeProofBytes};
use sha2::{Digest, Sha256};
use std::fmt::Write as _;
use std::hint::black_box;

use _core::paint_order::{PaintNode, Rect, compute_removed};
use _core::take_proof::verify_take_proof_impl;

fn bench_ping(c: &mut Criterion) {
    c.bench_function("ping", |b| b.iter(|| _core::ping_impl(black_box(41))));
}

/// A page-like layout: a card grid at increasing paint orders with header,
/// sidebar and a few overlays; about the node count of the Amazon fixture.
fn synthetic_page(n: usize) -> Vec<PaintNode> {
    let mut nodes = Vec::with_capacity(n);
    let mut seed: u64 = 0x2545_F491_4F6C_DD1D;
    let mut next = || {
        seed ^= seed << 13;
        seed ^= seed >> 7;
        seed ^= seed << 17;
        seed
    };
    for i in 0..n {
        let col = (i % 6) as f64;
        let row = (i / 6) as f64;
        let x = 20.0 + col * 200.0 + (next() % 8) as f64;
        let y = 120.0 + row * 60.0 + (next() % 8) as f64;
        let w = 150.0 + (next() % 60) as f64;
        let h = 40.0 + (next() % 20) as f64;
        nodes.push(PaintNode {
            id: i as u64 + 1,
            rect: Rect::new(x, y, x + w, y + h),
            paint_order: (i % 37) as i64 + 1,
            context: 0,
            add_to_union: next() % 4 != 0,
        });
    }
    // Overlays drawn last, covering part of the grid.
    for k in 0..3u64 {
        let y = 200.0 + k as f64 * 300.0;
        nodes.push(PaintNode {
            id: 100_000 + k,
            rect: Rect::new(0.0, y, 1300.0, y + 250.0),
            paint_order: 1000 + k as i64,
            context: 0,
            add_to_union: true,
        });
    }
    nodes
}

fn bench_paint_order(c: &mut Criterion) {
    let mut group = c.benchmark_group("paint_order");
    for &n in &[500usize, 2500, 7000] {
        let nodes = synthetic_page(n);
        group.bench_function(format!("compute_removed/{n}"), |b| {
            b.iter(|| compute_removed(black_box(&nodes)))
        });
    }
    group.finish();
}

struct SyntheticBundle {
    binding: Vec<u8>,
    session: Vec<u8>,
    gestures: Vec<u8>,
    events: Vec<u8>,
    media: Vec<u8>,
    capture: Vec<u8>,
    frames: Vec<u8>,
}

fn sha_hex(bytes: &[u8]) -> String {
    let digest = Sha256::digest(bytes);
    let mut out = String::with_capacity(64);
    for b in digest {
        let _ = write!(&mut out, "{b:02x}");
    }
    out
}

fn synthetic_uuid(tag: u32, idx: usize) -> String {
    format!("00000000-0000-4000-8000-{tag:04x}{idx:08x}")
}

fn synthetic_take_bundle(actions: usize, samples_per_gesture: usize) -> SyntheticBundle {
    let take = synthetic_uuid(1, 1);
    let start_ns: i64 = 1_000_000_000;
    let mut now_ns = start_ns;

    let mut events = String::new();
    let _ = writeln!(
        &mut events,
        "{{\"schema\":\"footwork.take/1\",\"take\":\"{take}\",\"what\":\"take_start\",\"clock\":\"CLOCK_UPTIME_RAW\",\"t_s\":0.0,\"host_ns\":{start_ns},\"uncertainty_ns\":0,\"profile\":\"efficient\"}}"
    );

    let mut gestures = String::new();
    let mut session = String::from("{\"t\":0.0,\"step\":0,\"kind\":\"start\"}\n");

    for a in 0..actions {
        let aid = synthetic_uuid(2, a + 1);
        let target = synthetic_uuid(3, a + 1);
        let gid = synthetic_uuid(4, a + 1);
        now_ns += 10_000_000;
        let act_start = now_ns;
        let t_s = ((act_start - start_ns) as f64) / 1e9;
        let _ = writeln!(
            &mut events,
            "{{\"schema\":\"footwork.take/1\",\"take\":\"{take}\",\"what\":\"action_start\",\"clock\":\"CLOCK_UPTIME_RAW\",\"t_s\":{t_s:?},\"host_ns\":{act_start},\"uncertainty_ns\":0,\"action_id\":\"{aid}\",\"target\":\"{target}\",\"command\":\"do\"}}"
        );

        let rec_start = act_start + 1_000_000;
        let mut posted = String::from("[");
        let mut last_sample_ns = rec_start;
        for s in 0..samples_per_gesture {
            if s > 0 {
                posted.push(',');
            }
            let sample_ns = rec_start + ((s as i64) + 1) * 1_000_000;
            last_sample_ns = sample_ns;
            let x = 200 + (s % 200);
            let y = 180 + (s % 100);
            let _ = write!(
                &mut posted,
                "{{\"t_ns\":{sample_ns},\"post_returned_ns\":{sample_ns},\"x\":{x},\"y\":{y},\"event\":\"move\",\"backing_scale\":2}}"
            );
        }
        posted.push(']');

        let arrived_ns = last_sample_ns + 1_000_000;
        let arrived_t_s = ((arrived_ns - start_ns) as f64) / 1e9;
        let _ = writeln!(
            &mut events,
            "{{\"schema\":\"footwork.take/1\",\"take\":\"{take}\",\"what\":\"pointer_arrived\",\"clock\":\"CLOCK_UPTIME_RAW\",\"t_s\":{arrived_t_s:?},\"host_ns\":{arrived_ns},\"uncertainty_ns\":0,\"action_id\":\"{aid}\",\"target\":\"{target}\",\"gesture_id\":\"{gid}\",\"kind\":\"approach\",\"completeness\":\"complete\"}}"
        );

        let act_end = arrived_ns + 5_000_000;
        let end_t_s = ((act_end - start_ns) as f64) / 1e9;
        let _ = writeln!(
            &mut events,
            "{{\"schema\":\"footwork.take/1\",\"take\":\"{take}\",\"what\":\"action_end\",\"clock\":\"CLOCK_UPTIME_RAW\",\"t_s\":{end_t_s:?},\"host_ns\":{act_end},\"uncertainty_ns\":0,\"action_id\":\"{aid}\",\"target\":\"{target}\",\"status\":\"returned\",\"gesture_count\":1}}"
        );

        let _ = writeln!(
            &mut gestures,
            "{{\"schema\":\"pointer_gesture/1\",\"gesture_id\":\"{gid}\",\"take\":\"{take}\",\"action_id\":\"{aid}\",\"label\":\"{target}\",\"clock\":\"CLOCK_UPTIME_RAW\",\"timestamp_unit\":\"ns\",\"kind\":\"approach\",\"outcome\":\"arrived\",\"completeness\":\"complete\",\"geometry_complete\":true,\"backing_scale\":2,\"recording_started_ns\":{rec_start},\"final_measured_ns\":{arrived_ns},\"posted_samples\":{posted}}}"
        );

        let step = a + 1;
        let t_do = (a as f64) * 2.0 + 1.0;
        let t_rec = t_do + 0.5;
        let _ = writeln!(
            &mut session,
            "{{\"t\":{t_do:?},\"step\":{step},\"kind\":\"do\",\"take\":\"{take}\",\"action_id\":\"{aid}\",\"dispatched\":true}}"
        );
        let _ = writeln!(
            &mut session,
            "{{\"t\":{t_rec:?},\"step\":{step},\"kind\":\"receipt\",\"take\":\"{take}\",\"action_id\":\"{aid}\",\"effect\":\"confirmed\",\"dispatched\":true}}"
        );
        now_ns = act_end;
    }

    let end_ns = now_ns + 10_000_000;
    let take_end_t_s = ((end_ns - start_ns) as f64) / 1e9;
    let _ = writeln!(
        &mut events,
        "{{\"schema\":\"footwork.take/1\",\"take\":\"{take}\",\"what\":\"take_end\",\"clock\":\"CLOCK_UPTIME_RAW\",\"t_s\":{take_end_t_s:?},\"host_ns\":{end_ns},\"uncertainty_ns\":0}}"
    );
    let _ = writeln!(
        &mut session,
        "{{\"t\":{:?},\"step\":{actions},\"kind\":\"done\",\"take\":\"{take}\",\"band\":\"not_judged\"}}",
        (actions as f64) * 2.0 + 2.0
    );

    let media = vec![b'x'; 4096];
    let capture = format!(
        "{{\"version\":1,\"target\":{{\"bundle_id\":\"com.example.app\",\"window_id\":42}},\"cursor\":{{\"value\":true,\"source\":\"effective\"}},\"canvas\":{{\"value\":{{\"width\":800,\"height\":600}},\"source\":\"effective\"}},\"scale\":{{\"value\":2,\"source\":\"effective\"}},\"fps\":{{\"value\":{{\"num\":30,\"den\":1}},\"source\":\"effective\"}},\"encoder\":{{\"value\":\"h264\",\"source\":\"effective\"}},\"profile\":{{\"value\":\"high\",\"source\":\"effective\"}},\"audio_source\":{{\"value\":\"silent\",\"source\":\"effective\"}},\"refresh_hz\":{{\"value\":60,\"source\":\"effective\"}},\"path\":\"take.mp4\",\"start_wall_unix_ns\":1,\"stop_wall_unix_ns\":2,\"stop_reason\":\"requested\",\"launch_mode\":{{\"mode\":\"product\"}},\"capture_stop_host_ticks\":{}}}",
        end_ns + 100_000_000
    )
    .into_bytes();
    let frames = format!(
        "{{\"version\":1,\"timescale\":30,\"timebase\":{{\"num\":1,\"den\":1}},\"clock_pairs\":[{{\"host_ticks\":{},\"wall_unix_ns\":1}}],\"rows\":[{{\"index\":0,\"pts\":0,\"display_host_ticks\":{}}},{{\"index\":1,\"pts\":1,\"display_host_ticks\":{}}}]}}",
        start_ns - 50_000_000,
        start_ns - 10_000_000,
        end_ns + 50_000_000
    )
    .into_bytes();

    let session_bytes = session.into_bytes();
    let gestures_bytes = gestures.into_bytes();
    let events_bytes = events.into_bytes();
    let binding_bytes = format!(
        "{{\"schema\":\"footwork.binding/1\",\"take\":\"{take}\",\"clock\":\"CLOCK_UPTIME_RAW\",\"window_id\":42,\"window\":[0,0,800,600],\"content\":[0,20,800,580],\"media_sha256\":\"{}\",\"capture_sha256\":\"{}\",\"frames_sha256\":\"{}\",\"session_sha256\":\"{}\",\"gestures_sha256\":\"{}\",\"events_sha256\":\"{}\"}}",
        sha_hex(&media),
        sha_hex(&capture),
        sha_hex(&frames),
        sha_hex(&session_bytes),
        sha_hex(&gestures_bytes),
        sha_hex(&events_bytes),
    )
    .into_bytes();

    SyntheticBundle {
        binding: binding_bytes,
        session: session_bytes,
        gestures: gestures_bytes,
        events: events_bytes,
        media,
        capture,
        frames,
    }
}

fn bench_take_proof(c: &mut Criterion) {
    let mut group = c.benchmark_group("take_proof");
    for &(label, actions, samples) in &[("baseline_tiny", 1usize, 1usize), ("medium_take", 50, 50)]
    {
        let bundle = synthetic_take_bundle(actions, samples);
        let proof = TakeProofBytes {
            binding: &bundle.binding,
            session: &bundle.session,
            gestures: &bundle.gestures,
            events: &bundle.events,
        };
        let ext = ExternalRecorderBytes {
            media_filename: "take.mp4",
            media: &bundle.media,
            capture: &bundle.capture,
            frames: &bundle.frames,
        };
        assert!(verify_take_proof_impl(&proof, Some(&ext)).is_ok());
        group.bench_function(format!("verify_take_proof_impl/{label}"), |b| {
            b.iter(|| verify_take_proof_impl(black_box(&proof), black_box(Some(&ext))).unwrap())
        });
    }
    group.finish();
}

criterion_group!(benches, bench_ping, bench_paint_order, bench_take_proof);
criterion_main!(benches);
