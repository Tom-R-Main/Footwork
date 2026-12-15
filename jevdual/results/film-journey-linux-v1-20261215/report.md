# Linux browser journey on an isolated X11 desktop

**One of two first attempts passed.** Both layouts later saved the intended project and supplied complete action evidence on the same build. The separate repeatability criterion failed.

The [registered checks](../../docs/experiments/film-journey-linux-v1.md) used local Harbor and Folio layouts on Ubuntu ARM64. Every launch used a fresh X server, temporary home, accessibility bus, profile, application state and held browser. There was no host display connection, network route, shared folder or recording. The receipts show the underlying Chromium and CUA versions. All ten attempts closed the holder, released the claim and cleaned up the scratch browser.

## First attempts and recovery

| Layout | Receipt | Result |
| --- | --- | --- |
| Harbor | [de2756f6](journey-harbor-de2756f6.json) | Completed nine actions and one save. |
| Folio | [de2756f6](journey-folio-de2756f6.json) | The fixture changed during startup. No action sent. |
| Folio | [1bdb30b3](journey-folio-1bdb30b3.json) | Blank startup preserved the initial scene. The browser reported the document unfocused. |
| Folio | [e6b98151](journey-folio-e6b98151.json) | The guest-launched browser failed the recorder's ownership check. |
| Folio | [dac37d73](journey-folio-dac37d73.json) | A CUA connection handle was compared with a persistent Chrome page ID. The check refused. |
| Folio | [4ee4fd1d](journey-folio-4ee4fd1d.json) | The correct catalog passed. Accessibility and the document disagreed about focus. |
| Folio | [431a1044](journey-folio-431a1044.json) | A title-only data document let the browser start before its single measured navigation. All nine actions and the save completed. |

## Repetition and diagnostics

The three-pair check at `431a1044` stopped after its [first Harbor attempt](journey-harbor-431a1044-rep1.json). The application confirmed the save. Only six moving arrivals had enough evidence. Three approaches were unassessed, including at least one required movement. The original aggregate cannot identify the leg or the cause. The result is **zero qualified out of six scheduled**, with one failed and five missing. There were no replacement attempts in this series.

A separate diagnostic pair at `8e3452cb` required a ledger match for each gesture and an independently established arrival for every movement. Only the two typing steps may stay still. A typing movement cannot compensate for missing movement evidence elsewhere.

| Receipt | Actions | Pointer posts | Established arrivals | Stationary types | Widest final poster call | Widest clock mapping |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Harbor](journey-harbor-8e3452cb.json) | 9 | 553 | 7 | 2 | 164,000 ns | 1,166 ns |
| [Folio](journey-folio-8e3452cb.json) | 9 | 611 | 7 | 2 | 377,958 ns | 1,042 ns |

Each diagnostic receipt shows seven confirmed application effects and two independent positive focus observations. The fixture checked the exact two fields and reopened its saved record. The wheel moved the panel before a new observation identified the desired filter. Neither diagnostic establishes video quality, human preference, Wayland support or a six-run pass.

For setup see the [Linux reproduction guide](../../docs/portable-linux-qualification.md). For the source and failure history see the [engineering notebook](../../docs/notebook/2026-12-14-portable-workflows.md).
