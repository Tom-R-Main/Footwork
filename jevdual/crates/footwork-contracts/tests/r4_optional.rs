#![cfg(all(feature = "annotations", feature = "sync"))]

use std::f64::consts::FRAC_PI_2;

use footwork_contracts::{
    ANNOTATION_SCHEMA_V1, ActionOp, AnnotationCanvas, AnnotationError, AnnotationItem,
    AnnotationKind, AnnotationOp, ArcGeometry, CanvasScope, ControlReply, ControlReplyStatus,
    Effect, FillStyle, HostShortcutRegistry, InkPhase, InkStroke, MAX_ANNOTATION_COORDINATE,
    OverlayRenderer, PREVIEW_SCHEMA_V1, Phase, Point2D, PreviewControlChannel, PreviewFrame,
    Rect2D, RgbaColor, SYNC_SCHEMA_V1, ShortcutAction, ShortcutBinding, StateChunk,
    StateTransferStager, StrokeStyle, SyncError, TextEmphasis, TextStyle, TextStyleVariant,
    UpdateHeader, compute_state_sha256, decode_action, decode_annotation_op, decode_update_header,
};

// ---------------------------------------------------------------- W7 Positive Cases

#[test]
fn w7_positive_label_arc_translucent_fill_and_complete_ink() {
    let scope = CanvasScope::new("canvas-main", 1).expect("valid canvas scope");
    let mut canvas = AnnotationCanvas::new(scope.clone()).expect("valid canvas");

    // Styled Title1 label with explicit hex color and translucent background fill.
    let title_style = TextStyle::new(
        TextStyleVariant::Title1,
        Some("Inter".to_string()),
        Some(TextEmphasis::Bold),
    )
    .expect("valid text style");
    let text_color = RgbaColor::parse_hex("#112233").expect("valid rgb hex");
    assert_eq!(text_color.alpha(), 1.0);
    assert!(!text_color.is_translucent());

    let translucent_bg = FillStyle::from_rgba(16, 32, 64, 0.35).expect("valid translucent fill");
    assert!(translucent_bg.color().is_translucent());
    assert!((translucent_bg.color().alpha() - 0.35).abs() < 1e-12);

    let label = AnnotationItem::label(
        "title-1",
        "Step 1: Verify target region",
        Point2D::new(64.0, 48.0).expect("point"),
        title_style,
        text_color,
        Some(translucent_bg),
    )
    .expect("valid label");
    let label_scoped = canvas.add_item(label).expect("add label");
    assert_eq!(label_scoped.canvas_id(), "canvas-main");
    assert_eq!(label_scoped.item_id(), "title-1");

    // Arc with finite geometry, positive radius, stroke, and translucent hex fill.
    let arc_geom = ArcGeometry::new(
        Point2D::new(240.0, 180.0).expect("center"),
        42.5,
        0.0,
        FRAC_PI_2,
    )
    .expect("valid arc");
    assert!((arc_geom.sweep_rad() - FRAC_PI_2).abs() < 1e-12);
    let arc_stroke = StrokeStyle::new(RgbaColor::parse_hex("#ff3366cc").expect("hex rgba"), 2.5)
        .expect("stroke");
    assert!(arc_stroke.color().is_translucent());
    let arc_fill = FillStyle::new(RgbaColor::parse_hex("#ff336633").expect("translucent hex"));
    assert!(arc_fill.color().is_translucent());

    let arc = AnnotationItem::arc("arc-1", arc_geom, arc_stroke, Some(arc_fill)).expect("arc");
    canvas.add_item(arc).expect("add arc");

    // Translucent filled rectangle via strict JSON wire decoder.
    let rect_json = br##"{
        "schema": "footwork.annotation/1",
        "canvas": { "canvas_id": "canvas-main", "display_id": 1 },
        "op": "rect",
        "item_id": "highlight-box",
        "rect": { "x": 100.0, "y": 120.0, "width": 320.0, "height": 180.0 },
        "fill": { "color": "#3366ff55" },
        "stroke": { "color": "#3366ff", "width_pt": 1.5 }
    }"##;
    let decoded_rect = decode_annotation_op(rect_json).expect("decode rect op");
    assert_eq!(decoded_rect.schema(), ANNOTATION_SCHEMA_V1);
    canvas.apply_op(decoded_rect).expect("apply rect op");

    // Multi-phase ink stroke finalized cleanly at InkPhase::End.
    let ink_style = StrokeStyle::new(RgbaColor::parse_hex("#00aa88").expect("color"), 3.0)
        .expect("ink stroke style");
    canvas
        .begin_ink_stroke(
            "ink-1",
            InkStroke::new(vec![Point2D::new(10.0, 10.0).expect("p0")], InkPhase::Begin)
                .expect("begin"),
            ink_style,
        )
        .expect("begin ink");
    canvas
        .update_ink_stroke(
            "ink-1",
            vec![Point2D::new(20.0, 25.0).expect("p1")],
            InkPhase::Update,
        )
        .expect("update ink");
    canvas
        .update_ink_stroke(
            "ink-1",
            vec![Point2D::new(35.0, 40.0).expect("p2")],
            InkPhase::End,
        )
        .expect("end ink");
    let committed_ink = canvas.commit_ink_stroke("ink-1").expect("commit ended ink");
    assert_eq!(committed_ink.item_id(), "ink-1");
    assert_eq!(canvas.staged_ink_count(), 0);
    assert_eq!(canvas.len(), 4);

    if let Some(item) = canvas.get("ink-1") {
        match item.kind() {
            AnnotationKind::Ink { stroke, .. } => {
                assert_eq!(stroke.phase(), InkPhase::End);
                assert_eq!(stroke.points().len(), 3);
            }
            other => panic!("expected Ink item, got {other:?}"),
        }
    } else {
        panic!("committed ink item missing");
    }

    let mut renderer = OverlayRenderer::new();
    let receipt = renderer.render(&canvas).expect("render overlay");
    assert_eq!(receipt.schema(), ANNOTATION_SCHEMA_V1);
    assert_eq!(receipt.frame_seq(), 1);
    assert_eq!(receipt.scopes(), &[scope]);
    assert_eq!(receipt.rendered_item_count(), 4);
    assert_eq!(receipt.desktop_input_count(), 0);
    assert!(!receipt.produces_desktop_input());
}

#[test]
fn w7_positive_two_canvases_share_local_item_id_with_zero_desktop_input() {
    let mut canvas_a = AnnotationCanvas::new(CanvasScope::new("display-left", 1).expect("scope a"))
        .expect("canvas a");
    let mut canvas_b =
        AnnotationCanvas::new(CanvasScope::new("display-right", 2).expect("scope b"))
            .expect("canvas b");

    let shared_label_a = AnnotationItem::label(
        "callout-1",
        "Primary display note",
        Point2D::new(12.0, 24.0).expect("pt"),
        TextStyle::new(TextStyleVariant::Title1, None, None).expect("style"),
        RgbaColor::parse_hex("#222222").expect("color"),
        None,
    )
    .expect("label a");
    let shared_label_b = AnnotationItem::label(
        "callout-1",
        "Secondary display note",
        Point2D::new(80.0, 90.0).expect("pt"),
        TextStyle::new(TextStyleVariant::Body, None, None).expect("style"),
        RgbaColor::parse_hex("#333333").expect("color"),
        None,
    )
    .expect("label b");

    let scoped_a = canvas_a.add_item(shared_label_a).expect("insert canvas a");
    let scoped_b = canvas_b.add_item(shared_label_b).expect("insert canvas b");
    assert_eq!(scoped_a.item_id(), "callout-1");
    assert_eq!(scoped_b.item_id(), "callout-1");
    assert_ne!(scoped_a, scoped_b);

    let mut renderer = OverlayRenderer::new();
    let receipt = renderer
        .render_canvases(&[&canvas_a, &canvas_b])
        .expect("multi-canvas render");
    assert_eq!(receipt.rendered_item_count(), 2);
    assert_eq!(receipt.rendered_ids(), &[scoped_a, scoped_b]);
    assert_eq!(receipt.desktop_input_count(), 0);
    assert!(!receipt.produces_desktop_input());
}

#[test]
fn w7_positive_host_shortcut_registration_and_retirement() {
    let mut registry = HostShortcutRegistry::new();
    assert!(registry.helper_available());
    assert_eq!(registry.active_count(), 0);

    let toggle = ShortcutBinding::new(
        "toggle-overlay",
        "Cmd+Shift+O",
        ShortcutAction::TogglePresentation,
    )
    .expect("toggle binding");
    let stop = ShortcutBinding::new("stop-work", "Cmd+Shift+.", ShortcutAction::RequestStop)
        .expect("stop binding");

    registry.register(toggle).expect("register toggle");
    registry.register(stop).expect("register stop");
    assert_eq!(registry.active_count(), 2);
    assert!(registry.is_active("toggle-overlay"));
    assert!(registry.is_active("stop-work"));

    let retired = registry.retire("toggle-overlay").expect("retire toggle");
    assert_eq!(retired.shortcut_id(), "toggle-overlay");
    assert_eq!(registry.active_count(), 1);
    assert!(!registry.is_active("toggle-overlay"));
    assert_eq!(registry.retired_ids(), &["toggle-overlay"]);

    // Duplicate ID or duplicate chord while active is rejected.
    let dup_id = ShortcutBinding::new("stop-work", "Cmd+Shift+X", ShortcutAction::ClearAnnotations)
        .expect("dup id");
    assert!(matches!(
        registry.register(dup_id),
        Err(AnnotationError::DuplicateShortcutId(_))
    ));
    let dup_chord = ShortcutBinding::new(
        "other-stop",
        "Cmd+Shift+.",
        ShortcutAction::ClearAnnotations,
    )
    .expect("dup chord");
    assert!(matches!(
        registry.register(dup_chord),
        Err(AnnotationError::DuplicateShortcutChord(_))
    ));
}

// ---------------------------------------------------------------- W7 Negative Cases

#[test]
fn w7_negative_rejects_text_styles_in_color_fields_and_invalid_ops() {
    // Text styles and named strings MUST never be accepted into a color field.
    for invalid_color in [
        "title1",
        "headline",
        "bold",
        "body",
        "monospace",
        "red",
        "#fff",
        "112233",
        "",
    ] {
        let err = RgbaColor::parse_hex(invalid_color).expect_err("must reject invalid color");
        assert!(
            matches!(err, AnnotationError::InvalidColor(_)),
            "expected InvalidColor for {invalid_color:?}, got {err:?}"
        );
        assert_eq!(err.kind(), "invalid_color");

        let quoted = format!("\"{invalid_color}\"");
        assert!(serde_json::from_str::<RgbaColor>(&quoted).is_err());
    }

    // Invalid translucent alpha values rejected as InvalidColor.
    for bad_alpha in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY, -0.01, 1.01] {
        assert!(matches!(
            RgbaColor::from_rgba(10, 20, 30, bad_alpha),
            Err(AnnotationError::InvalidColor(_))
        ));
    }

    // JSON wire payload placing "title1" into label color field is strictly rejected.
    let bad_label_color = br#"{
        "schema": "footwork.annotation/1",
        "canvas": { "canvas_id": "main", "display_id": 1 },
        "op": "label",
        "item_id": "lbl-bad",
        "text": "Hello",
        "anchor": { "x": 10.0, "y": 20.0 },
        "text_style": { "variant": "title1" },
        "color": "title1"
    }"#;
    assert!(matches!(
        decode_annotation_op(bad_label_color),
        Err(AnnotationError::InvalidColor(ref raw)) if raw == "title1"
    ));

    // JSON wire payload placing "headline" into fill color field is rejected.
    let bad_fill_color = br#"{
        "schema": "footwork.annotation/1",
        "canvas": { "canvas_id": "main", "display_id": 1 },
        "op": "rect",
        "item_id": "rect-bad",
        "rect": { "x": 0.0, "y": 0.0, "width": 50.0, "height": 50.0 },
        "fill": { "color": "headline" }
    }"#;
    assert!(matches!(
        decode_annotation_op(bad_fill_color),
        Err(AnnotationError::InvalidColor(ref raw)) if raw == "headline"
    ));

    // Unsupported operation kinds (including input/dispatch attempts) are rejected.
    let unsupported_op = br#"{
        "schema": "footwork.annotation/1",
        "canvas": { "canvas_id": "main", "display_id": 1 },
        "op": "click",
        "item_id": "not-allowed"
    }"#;
    assert!(matches!(
        decode_annotation_op(unsupported_op),
        Err(AnnotationError::UnsupportedOperation(ref op)) if op == "click"
    ));

    // Missing action-specific attributes: Label missing text_style, Arc missing arc geometry.
    let label_missing_style = br##"{
        "schema": "footwork.annotation/1",
        "canvas": { "canvas_id": "main", "display_id": 1 },
        "op": "label",
        "item_id": "lbl-1",
        "text": "Missing style",
        "anchor": { "x": 1.0, "y": 2.0 },
        "color": "#112233"
    }"##;
    assert!(matches!(
        decode_annotation_op(label_missing_style),
        Err(AnnotationError::MissingAttribute {
            op: "label",
            attribute: "text_style"
        })
    ));

    let arc_missing_geometry = br##"{
        "schema": "footwork.annotation/1",
        "canvas": { "canvas_id": "main", "display_id": 1 },
        "op": "arc",
        "item_id": "arc-1",
        "stroke": { "color": "#112233", "width_pt": 2.0 }
    }"##;
    assert!(matches!(
        decode_annotation_op(arc_missing_geometry),
        Err(AnnotationError::MissingAttribute {
            op: "arc",
            attribute: "arc"
        })
    ));

    // Unknown text style variant rejected.
    let unknown_text_style = br##"{
        "schema": "footwork.annotation/1",
        "canvas": { "canvas_id": "main", "display_id": 1 },
        "op": "label",
        "item_id": "lbl-2",
        "text": "Bad variant",
        "anchor": { "x": 1.0, "y": 2.0 },
        "text_style": { "variant": "headline" },
        "color": "#112233"
    }"##;
    assert!(matches!(
        decode_annotation_op(unknown_text_style),
        Err(AnnotationError::InvalidTextStyle(ref raw)) if raw == "headline"
    ));
}

#[test]
fn w7_negative_rejects_partial_ink_duplicate_ids_and_non_finite_geometry() {
    let mut canvas =
        AnnotationCanvas::new(CanvasScope::new("main", 1).expect("scope")).expect("canvas");
    let style = StrokeStyle::new(RgbaColor::parse_hex("#ff0000").expect("red"), 2.0).expect("s");

    // Direct add of partial ink stroke (Begin or Update) is rejected.
    for phase in [InkPhase::Begin, InkPhase::Update] {
        let partial =
            InkStroke::new(vec![Point2D::new(1.0, 2.0).expect("pt")], phase).expect("ink");
        let item = AnnotationItem::ink("ink-partial", partial, style).expect("item");
        assert!(matches!(
            canvas.add_item(item),
            Err(AnnotationError::IncompleteInkStroke { phase: got }) if got == phase
        ));
    }

    // Streaming ink commit before InkPhase::End is rejected without mutating committed items.
    canvas
        .begin_ink_stroke(
            "ink-stream",
            InkStroke::new(vec![Point2D::new(0.0, 0.0).expect("p0")], InkPhase::Begin).expect("b"),
            style,
        )
        .expect("begin");
    assert!(matches!(
        canvas.commit_ink_stroke("ink-stream"),
        Err(AnnotationError::IncompleteInkStroke {
            phase: InkPhase::Begin
        })
    ));
    canvas
        .update_ink_stroke(
            "ink-stream",
            vec![Point2D::new(5.0, 5.0).expect("p1")],
            InkPhase::Update,
        )
        .expect("update");
    assert!(matches!(
        canvas.commit_ink_stroke("ink-stream"),
        Err(AnnotationError::IncompleteInkStroke {
            phase: InkPhase::Update
        })
    ));
    assert!(canvas.is_empty());

    // Wire JSON partial ink stroke is rejected when applied to canvas.
    let partial_ink_json = br##"{
        "schema": "footwork.annotation/1",
        "canvas": { "canvas_id": "main", "display_id": 1 },
        "op": "ink",
        "item_id": "ink-wire-partial",
        "ink": {
            "points": [{ "x": 1.0, "y": 2.0 }],
            "phase": "update"
        },
        "stroke": { "color": "#00ff00", "width_pt": 1.0 }
    }"##;
    let op = decode_annotation_op(partial_ink_json).expect("decodes structured ink op");
    assert!(matches!(
        canvas.apply_op(op),
        Err(AnnotationError::IncompleteInkStroke {
            phase: InkPhase::Update
        })
    ));

    // Duplicate item_id in the SAME canvas is strictly rejected.
    let rect = AnnotationItem::rect(
        "dup-item",
        Rect2D::new(0.0, 0.0, 40.0, 20.0).expect("rect"),
        None,
        Some(style),
    )
    .expect("rect item");
    canvas.add_item(rect.clone()).expect("first insert");
    assert!(matches!(
        canvas.add_item(rect),
        Err(AnnotationError::DuplicateItemId {
            ref canvas_id,
            ref item_id
        }) if canvas_id == "main" && item_id == "dup-item"
    ));

    // Ambiguous / empty IDs are rejected.
    for bad_id in ["", "   ", " padded", "padded ", "bad\nid"] {
        assert!(matches!(
            CanvasScope::new(bad_id, 1),
            Err(AnnotationError::InvalidIdentifier { .. })
        ));
    }

    // Non-finite, non-positive, and out-of-range geometry are rejected.
    assert!(matches!(
        Point2D::new(f64::NAN, 0.0),
        Err(AnnotationError::NonFiniteGeometry { field: "x" })
    ));
    assert!(matches!(
        Point2D::new(0.0, f64::INFINITY),
        Err(AnnotationError::NonFiniteGeometry { field: "y" })
    ));
    assert!(matches!(
        Point2D::new(MAX_ANNOTATION_COORDINATE + 1.0, 0.0),
        Err(AnnotationError::OutOfRangeGeometry { field: "x", .. })
    ));
    assert!(matches!(
        Rect2D::new(0.0, 0.0, 0.0, 10.0),
        Err(AnnotationError::NonPositiveGeometry { field: "width", .. })
    ));
    assert!(matches!(
        Rect2D::new(0.0, 0.0, 10.0, -4.0),
        Err(AnnotationError::NonPositiveGeometry {
            field: "height",
            ..
        })
    ));
    let origin = Point2D::new(0.0, 0.0).expect("origin");
    assert!(matches!(
        ArcGeometry::new(origin, -1.0, 0.0, 1.0),
        Err(AnnotationError::NonPositiveGeometry {
            field: "radius",
            ..
        })
    ));
    assert!(matches!(
        ArcGeometry::new(origin, f64::NAN, 0.0, 1.0),
        Err(AnnotationError::NonFiniteGeometry { field: "radius" })
    ));
    assert!(matches!(
        ArcGeometry::new(origin, 10.0, 1.0, 1.0),
        Err(AnnotationError::NonPositiveGeometry {
            field: "arc_sweep_rad",
            ..
        })
    ));
    assert!(matches!(
        StrokeStyle::new(RgbaColor::parse_hex("#112233").expect("c"), 0.0),
        Err(AnnotationError::NonPositiveGeometry {
            field: "width_pt",
            ..
        })
    ));
}

// ---------------------------------------------------------------- W8 Positive Cases

#[test]
fn w8_positive_chunked_revision_sync_and_preview_burst_isolation() {
    // 1. Revision-bound chunked state transfer (out-of-order chunk arrival + SHA-256 commit).
    let mut stager = StateTransferStager::new(b"initial-v0".to_vec());
    assert_eq!(stager.schema(), SYNC_SCHEMA_V1);
    assert_eq!(stager.revision(), 0);
    assert_eq!(stager.state_digest(), compute_state_sha256(b"initial-v0"));

    let next_state = b"chunk-zero|chunk-one|chunk-two".to_vec();
    let expected_sha256 = compute_state_sha256(&next_state);
    let header_json = format!(
        r#"{{
            "schema": "footwork.sync/1",
            "update_id": "upd-rev1",
            "base_revision": 0,
            "total_chunks": 3,
            "expected_sha256": "{expected_sha256}",
            "max_chunk_bytes": 12
        }}"#
    );
    let header = decode_update_header(header_json.as_bytes()).expect("decode header");
    assert_eq!(header.schema(), SYNC_SCHEMA_V1);
    stager.begin_update(header).expect("begin update");

    // Stage chunks out of order (2, 0, 1); stager must reassemble in index order 0..3.
    stager
        .stage_chunk(StateChunk::new("upd-rev1", 2, next_state[21..].to_vec()))
        .expect("chunk 2");
    stager
        .stage_chunk(StateChunk::new("upd-rev1", 0, next_state[..11].to_vec()))
        .expect("chunk 0");
    stager
        .stage_chunk(StateChunk::new("upd-rev1", 1, next_state[11..21].to_vec()))
        .expect("chunk 1");

    let receipt = stager.commit("upd-rev1").expect("atomic commit");
    assert_eq!(receipt.schema(), SYNC_SCHEMA_V1);
    assert_eq!(receipt.update_id(), "upd-rev1");
    assert_eq!(receipt.previous_revision(), 0);
    assert_eq!(receipt.new_revision(), 1);
    assert_eq!(receipt.state_digest(), expected_sha256);
    assert_eq!(receipt.chunk_count(), 3);
    assert_eq!(receipt.total_bytes(), next_state.len());
    assert_eq!(stager.revision(), 1);
    assert_eq!(stager.committed_state(), next_state.as_slice());

    // 2. Preview burst congestion completely isolated from ordered FIFO control replies.
    let mut channel = PreviewControlChannel::new(3, 8).expect("channel");
    let mut expected_seqs = Vec::new();
    for round in 1..=6u64 {
        channel
            .push_control_reply(
                ControlReply::new(
                    round,
                    format!("ctrl-{round}"),
                    if round % 2 == 0 {
                        ControlReplyStatus::Settled
                    } else {
                        ControlReplyStatus::Accepted
                    },
                    None,
                )
                .expect("reply"),
            )
            .expect("push control reply");
        expected_seqs.push(round);

        // Flood 80 preview frames per control reply (480 total frames into capacity-3 queue).
        for offset in 1..=80u64 {
            let seq = (round - 1) * 80 + offset;
            let frame = PreviewFrame::new(
                seq,
                1,
                1920,
                1080,
                seq * 16_666_667,
                vec![(seq & 0xff) as u8; 16],
            )
            .expect("frame");
            assert_eq!(frame.schema(), PREVIEW_SCHEMA_V1);
            channel.push_preview(frame).expect("push preview");
        }
    }

    let reader = channel.preview_reader();
    assert_eq!(reader.schema(), PREVIEW_SCHEMA_V1);
    assert!(!reader.has_action_authority());
    assert!(!reader.has_control_authority());
    assert_eq!(reader.buffered_count(), 3);
    assert_eq!(reader.coalesced_frames(), 477);
    let retained_seqs: Vec<u64> = reader
        .buffered_frames()
        .map(PreviewFrame::frame_seq)
        .collect();
    assert_eq!(retained_seqs, vec![478, 479, 480]);

    // Control replies remained completely uncorrupted and strictly FIFO ordered.
    let mut drained_seqs = Vec::new();
    while let Some(reply) = channel.pop_control_reply() {
        drained_seqs.push(reply.reply_seq());
    }
    assert_eq!(drained_seqs, expected_seqs);
}

// ---------------------------------------------------------------- W8 Negative Cases

#[test]
fn w8_negative_rejects_duplicate_mismatch_incomplete_interleaved_tampered_and_replay() {
    let mut stager = StateTransferStager::new(b"baseline".to_vec());
    let baseline_digest = stager.state_digest().to_string();

    let v1 = b"state-revision-one".to_vec();
    let v1_digest = compute_state_sha256(&v1);

    // Reject zero chunks and invalid SHA-256 format.
    assert!(matches!(
        stager.begin_update(UpdateHeader::new("bad-zero", 0, 0, v1_digest.clone(), 64)),
        Err(SyncError::InvalidChunkCount { total_chunks: 0 })
    ));
    assert!(matches!(
        stager.begin_update(UpdateHeader::new("bad-hash", 0, 1, "NOT_A_SHA256", 64)),
        Err(SyncError::InvalidDigestFormat { .. })
    ));

    // Reject mismatched base_revision on creation / restoration.
    assert!(matches!(
        stager.begin_update(UpdateHeader::new("bad-rev", 5, 1, v1_digest.clone(), 64)),
        Err(SyncError::RevisionMismatch {
            expected: 0,
            actual: 5
        })
    ));

    // Begin valid 2-chunk update.
    stager
        .begin_update(UpdateHeader::new("upd-1", 0, 2, v1_digest.clone(), 10))
        .expect("begin upd-1");

    // Reject interleaved concurrent update while upd-1 is staged.
    assert!(matches!(
        stager.begin_update(UpdateHeader::new("upd-concurrent", 0, 1, v1_digest.clone(), 32)),
        Err(SyncError::InterleavedUpdate {
            ref active_update_id,
            ref attempted_update_id
        }) if active_update_id == "upd-1" && attempted_update_id == "upd-concurrent"
    ));

    // Reject duplicate creation of already-staged update_id.
    assert!(matches!(
        stager.begin_update(UpdateHeader::new("upd-1", 0, 2, v1_digest.clone(), 10)),
        Err(SyncError::DuplicateUpdate { ref update_id }) if update_id == "upd-1"
    ));

    // Reject oversized chunk, out-of-range chunk_index, and wrong update_id.
    assert!(matches!(
        stager.stage_chunk(StateChunk::new("upd-1", 0, vec![0u8; 11])),
        Err(SyncError::ChunkTooLarge {
            actual: 11,
            max: 10
        })
    ));
    assert!(matches!(
        stager.stage_chunk(StateChunk::new("upd-1", 2, vec![1u8; 4])),
        Err(SyncError::ChunkIndexOutOfRange {
            chunk_index: 2,
            total_chunks: 2
        })
    ));
    assert!(matches!(
        stager.stage_chunk(StateChunk::new("other-upd", 0, vec![1u8; 4])),
        Err(SyncError::UpdateIdMismatch { .. })
    ));

    // Stage only chunk 0 and reject duplicate chunk 0.
    stager
        .stage_chunk(StateChunk::new("upd-1", 0, v1[..9].to_vec()))
        .expect("stage chunk 0");
    assert!(matches!(
        stager.stage_chunk(StateChunk::new("upd-1", 0, v1[..9].to_vec())),
        Err(SyncError::DuplicateChunk { chunk_index: 0, .. })
    ));

    // Interrupted / incomplete edit cannot commit and leaves revision untouched.
    assert!(matches!(
        stager.commit("upd-1"),
        Err(SyncError::IncompleteUpdate {
            received_chunks: 1,
            expected_chunks: 2,
            ..
        })
    ));
    assert_eq!(stager.revision(), 0);
    assert_eq!(stager.state_digest(), baseline_digest);

    // Complete chunk 1 and commit cleanly.
    stager
        .stage_chunk(StateChunk::new("upd-1", 1, v1[9..].to_vec()))
        .expect("stage chunk 1");
    stager.commit("upd-1").expect("commit upd-1");
    assert_eq!(stager.revision(), 1);
    assert_eq!(stager.state_digest(), v1_digest);

    // Tampered SHA-256 digest is rejected and leaves revision 1 completely untouched.
    let v2 = b"clean-v2-payload".to_vec();
    let v2_digest = compute_state_sha256(&v2);
    stager
        .begin_update(UpdateHeader::new(
            "upd-tampered",
            1,
            2,
            v2_digest.clone(),
            16,
        ))
        .expect("begin tampered");
    stager
        .stage_chunk(StateChunk::new("upd-tampered", 0, v2[..8].to_vec()))
        .expect("chunk 0");
    let mut corrupted = v2[8..].to_vec();
    corrupted[0] ^= 0xff;
    stager
        .stage_chunk(StateChunk::new("upd-tampered", 1, corrupted))
        .expect("chunk 1 corrupted");
    assert!(matches!(
        stager.commit("upd-tampered"),
        Err(SyncError::DigestMismatch { .. })
    ));
    assert_eq!(stager.revision(), 1);
    assert_eq!(stager.state_digest(), v1_digest);
    assert_eq!(stager.committed_state(), v1.as_slice());
    assert!(!stager.has_staged_update());

    // Stage an incomplete edit, then restart(): staged incomplete edit is cleared,
    // revision 1 is preserved, zero mutations replay, and prior update_ids are rejected!
    stager
        .begin_update(UpdateHeader::new(
            "upd-interrupted",
            1,
            2,
            v2_digest.clone(),
            16,
        ))
        .expect("begin interrupted");
    stager
        .stage_chunk(StateChunk::new("upd-interrupted", 0, v2[..8].to_vec()))
        .expect("partial chunk");

    let restart = stager.restart();
    assert_eq!(restart.preserved_revision(), 1);
    assert_eq!(restart.preserved_digest(), v1_digest);
    assert_eq!(
        restart.discarded_staged_update_id(),
        Some("upd-interrupted")
    );
    assert_eq!(restart.replayed_mutations(), 0);
    assert!(!stager.has_staged_update());
    assert_eq!(stager.revision(), 1);

    // Replaying previously committed upd-1 (with old OR current revision) is rejected.
    assert!(matches!(
        stager.begin_update(UpdateHeader::new("upd-1", 0, 1, v1_digest.clone(), 32)),
        Err(SyncError::DuplicateUpdate { ref update_id }) if update_id == "upd-1"
    ));
    assert!(matches!(
        stager.begin_update(UpdateHeader::new("upd-1", 1, 1, v1_digest, 32)),
        Err(SyncError::DuplicateUpdate { ref update_id }) if update_id == "upd-1"
    ));
    // Replaying the interrupted pre-restart update_id is also rejected.
    assert!(matches!(
        stager.begin_update(UpdateHeader::new("upd-interrupted", 1, 1, v2_digest, 32)),
        Err(SyncError::DuplicateUpdate { ref update_id }) if update_id == "upd-interrupted"
    ));
}

// ---------------------------------------------------------------- Withdrawal Cases

#[test]
fn r4_withdrawal_helper_loss_withdraws_only_shortcuts_and_preserves_local_work() {
    let mut shortcuts = HostShortcutRegistry::new();
    shortcuts
        .register(
            ShortcutBinding::new("sc-1", "Cmd+Shift+P", ShortcutAction::TogglePresentation)
                .expect("sc-1"),
        )
        .expect("register sc-1");
    shortcuts
        .register(
            ShortcutBinding::new("sc-2", "Cmd+Shift+C", ShortcutAction::ClearAnnotations)
                .expect("sc-2"),
        )
        .expect("register sc-2");

    // Simulate optional shortcut helper loss.
    let withdrawal = shortcuts.on_helper_lost("shortcut helper exited");
    assert!(!withdrawal.helper_available());
    assert!(!withdrawal.local_operations_affected());
    assert_eq!(withdrawal.reason(), "shortcut helper exited");
    assert_eq!(withdrawal.retired_shortcut_ids(), &["sc-1", "sc-2"]);
    assert!(!shortcuts.helper_available());
    assert_eq!(shortcuts.active_count(), 0);
    assert_eq!(
        shortcuts.last_withdrawal_reason(),
        Some("shortcut helper exited")
    );

    // Further shortcut registration is rejected while helper is lost.
    let late = ShortcutBinding::new("sc-3", "Cmd+Shift+S", ShortcutAction::RequestStop)
        .expect("late binding");
    assert!(matches!(
        shortcuts.register(late),
        Err(AnnotationError::ShortcutHelperUnavailable)
    ));

    // Local presentation canvas, overlay render, and local R1 action contract decoding
    // remain completely unaffected by helper loss.
    let mut canvas =
        AnnotationCanvas::new(CanvasScope::new("local-canvas", 1).expect("scope")).expect("canvas");
    canvas
        .add_item(
            AnnotationItem::label(
                "local-note",
                "Local overlay survives helper loss",
                Point2D::new(20.0, 20.0).expect("pt"),
                TextStyle::new(TextStyleVariant::Body, None, None).expect("style"),
                RgbaColor::parse_hex("#111111").expect("color"),
                None,
            )
            .expect("label"),
        )
        .expect("add local label");
    let mut renderer = OverlayRenderer::new();
    let render = renderer.render(&canvas).expect("render after helper loss");
    assert_eq!(render.rendered_item_count(), 1);
    assert_eq!(render.desktop_input_count(), 0);

    let r1_envelope = br#"{
        "schema_version": "1",
        "exit_code": 0,
        "command_completed": true,
        "effect_verification": "not_asserted",
        "output": "",
        "diagnostics": "",
        "data": {
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "resolved",
                "dispatched": true,
                "effect": "confirmed"
            }
        },
        "error": null
    }"#;
    let decoded = decode_action(r1_envelope)
        .expect("decode R1 action")
        .expect("action present");
    assert_eq!(decoded.op(), ActionOp::Click);
    assert_eq!(decoded.phase(), Phase::Resolved);
    assert_eq!(decoded.effect(), Some(&Effect::Confirmed));
}

#[test]
fn r4_withdrawal_preview_closure_rejects_sends_and_leaves_local_state_intact() {
    let mut channel = PreviewControlChannel::new(2, 4).expect("channel");
    let mut stager = StateTransferStager::new(b"local-v0".to_vec());

    // Commit revision 1 before preview closure.
    let state_v1 = b"local-v1-committed".to_vec();
    let digest_v1 = compute_state_sha256(&state_v1);
    stager
        .begin_update(UpdateHeader::new("local-u1", 0, 1, digest_v1.clone(), 64))
        .expect("begin u1");
    stager
        .stage_chunk(StateChunk::new("local-u1", 0, state_v1.clone()))
        .expect("chunk u1");
    stager.commit("local-u1").expect("commit u1");

    // Push a preview frame, then explicitly close the optional preview/control channel.
    channel
        .push_preview(PreviewFrame::new(1, 1, 640, 480, 100, vec![7u8; 8]).expect("frame"))
        .expect("push frame");
    let closure = channel.close("host disabled optional preview");
    assert_eq!(closure.schema(), PREVIEW_SCHEMA_V1);
    assert_eq!(closure.reason(), "host disabled optional preview");
    assert_eq!(closure.discarded_preview_frames(), 1);
    assert!(closure.local_state_intact());
    assert!(channel.is_closed());
    assert_eq!(
        channel.closure_reason(),
        Some("host disabled optional preview")
    );
    assert!(channel.preview_reader().is_closed());
    assert_eq!(
        channel.preview_reader().closure_reason(),
        Some("host disabled optional preview")
    );

    // Further preview and control sends are rejected with ChannelClosed.
    assert!(matches!(
        channel.push_preview(PreviewFrame::new(2, 1, 640, 480, 200, vec![9u8; 8]).expect("f2")),
        Err(SyncError::ChannelClosed { ref reason }) if reason == "host disabled optional preview"
    ));
    assert!(matches!(
        channel.push_control_reply(
            ControlReply::new(1, "req-after-close", ControlReplyStatus::Stopped, None).expect("r")
        ),
        Err(SyncError::ChannelClosed { ref reason }) if reason == "host disabled optional preview"
    ));

    // Local committed state and subsequent local revisions remain completely intact!
    assert_eq!(stager.revision(), 1);
    assert_eq!(stager.state_digest(), digest_v1);
    assert_eq!(stager.committed_state(), state_v1.as_slice());

    let state_v2 = b"local-v2-after-preview-close".to_vec();
    let digest_v2 = compute_state_sha256(&state_v2);
    stager
        .begin_update(UpdateHeader::new("local-u2", 1, 1, digest_v2.clone(), 64))
        .expect("begin u2 after preview close");
    stager
        .stage_chunk(StateChunk::new("local-u2", 0, state_v2.clone()))
        .expect("chunk u2");
    let commit_v2 = stager.commit("local-u2").expect("commit u2");
    assert_eq!(commit_v2.new_revision(), 2);
    assert_eq!(stager.state_digest(), digest_v2);
    assert_eq!(stager.committed_state(), state_v2.as_slice());
}

#[test]
fn w7_wire_decode_rejects_duplicate_keys_wrong_schema_and_extraneous_fields() {
    let dup_key = br#"{
        "schema": "footwork.annotation/1",
        "schema": "footwork.annotation/1",
        "canvas": { "canvas_id": "main", "display_id": 1 },
        "op": "clear"
    }"#;
    assert!(matches!(
        decode_annotation_op(dup_key),
        Err(AnnotationError::InvalidJson(_))
    ));

    let wrong_schema = br#"{
        "schema": "footwork.annotation/99",
        "canvas": { "canvas_id": "main", "display_id": 1 },
        "op": "clear"
    }"#;
    assert!(matches!(
        decode_annotation_op(wrong_schema),
        Err(AnnotationError::UnsupportedSchema {
            expected: ANNOTATION_SCHEMA_V1,
            ..
        })
    ));

    let clear_with_unexpected_field = br#"{
        "schema": "footwork.annotation/1",
        "canvas": { "canvas_id": "main", "display_id": 1 },
        "op": "clear",
        "item_id": "not-valid-on-clear"
    }"#;
    assert!(matches!(
        decode_annotation_op(clear_with_unexpected_field),
        Err(AnnotationError::UnexpectedField {
            container: "clear",
            ref field
        }) if field == "item_id"
    ));

    // Also test W7 valid remove + clear ops through decode_annotation_op.
    let mut canvas =
        AnnotationCanvas::new(CanvasScope::new("main", 1).expect("scope")).expect("canvas");
    let label_json = br##"{
        "schema": "footwork.annotation/1",
        "canvas": { "canvas_id": "main", "display_id": 1 },
        "op": "label",
        "item_id": "lbl-wire",
        "text": "Wire Label",
        "anchor": { "x": 15.0, "y": 25.0 },
        "text_style": { "variant": "monospace", "font_family": null, "emphasis": "semibold" },
        "color": "#aabbccdd"
    }"##;
    let add_op = decode_annotation_op(label_json).expect("decode label");
    assert!(matches!(add_op, AnnotationOp::AddItem { .. }));
    canvas.apply_op(add_op).expect("apply label");
    assert_eq!(canvas.len(), 1);

    let remove_json = br#"{
        "schema": "footwork.annotation/1",
        "canvas": { "canvas_id": "main", "display_id": 1 },
        "op": "remove",
        "item_id": "lbl-wire"
    }"#;
    canvas
        .apply_op(decode_annotation_op(remove_json).expect("decode remove"))
        .expect("apply remove");
    assert!(canvas.is_empty());

    // Duplicate canvas_id passed to multi-canvas overlay render is rejected.
    let dup_canvas =
        AnnotationCanvas::new(CanvasScope::new("main", 2).expect("scope")).expect("dup canvas");
    let mut renderer = OverlayRenderer::new();
    assert!(matches!(
        renderer.render_canvases(&[&canvas, &dup_canvas]),
        Err(AnnotationError::DuplicateCanvasId(ref id)) if id == "main"
    ));
}

#[test]
fn w8_negative_preview_bounds_control_backpressure_and_header_decode() {
    assert!(matches!(
        PreviewControlChannel::new(0, 4),
        Err(SyncError::InvalidCapacity {
            queue: "preview",
            capacity: 0
        })
    ));
    assert!(matches!(
        PreviewControlChannel::new(4, 0),
        Err(SyncError::InvalidCapacity {
            queue: "control_replies",
            capacity: 0
        })
    ));
    assert!(matches!(
        PreviewFrame::new(1, 1, 0, 720, 0, vec![1u8; 4]),
        Err(SyncError::InvalidPreviewDimensions {
            width: 0,
            height: 720
        })
    ));

    // Bounded control queue rejects overflow cleanly without dropping existing replies.
    let mut channel = PreviewControlChannel::new(2, 2).expect("channel");
    channel
        .push_control_reply(
            ControlReply::new(1, "c-1", ControlReplyStatus::Accepted, None).expect("r1"),
        )
        .expect("push r1");
    channel
        .push_control_reply(
            ControlReply::new(2, "c-2", ControlReplyStatus::Settled, None).expect("r2"),
        )
        .expect("push r2");
    assert!(matches!(
        channel.push_control_reply(
            ControlReply::new(3, "c-3", ControlReplyStatus::Rejected, None).expect("r3"),
        ),
        Err(SyncError::ControlQueueFull { capacity: 2 })
    ));
    assert_eq!(channel.pop_control_reply().expect("first").reply_seq(), 1);
    assert_eq!(channel.pop_control_reply().expect("second").reply_seq(), 2);

    // Wire header decoder rejects wrong schema, duplicate keys, and uppercase/short digests.
    let bad_schema = br#"{
        "schema": "footwork.sync/9",
        "update_id": "u1",
        "base_revision": 0,
        "total_chunks": 1,
        "expected_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "max_chunk_bytes": 64
    }"#;
    assert!(matches!(
        decode_update_header(bad_schema),
        Err(SyncError::UnsupportedSchema {
            expected: SYNC_SCHEMA_V1,
            ..
        })
    ));

    let dup_header_key = br#"{
        "schema": "footwork.sync/1",
        "update_id": "u1",
        "update_id": "u2",
        "base_revision": 0,
        "total_chunks": 1,
        "expected_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "max_chunk_bytes": 64
    }"#;
    assert!(matches!(
        decode_update_header(dup_header_key),
        Err(SyncError::InvalidJson(_))
    ));
}
