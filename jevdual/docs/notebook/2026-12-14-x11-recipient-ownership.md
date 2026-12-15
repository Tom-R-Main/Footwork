# X11 recipient lookup and native buffer ownership

## FWXR1 · prediction · 2026-12-14 23:29
Hypothesis: The separate Linux recipient path used by point_drag.app_at still converts XGetClassHint results through c_char_p. XFree then receives a Python buffer's address, and a non-null empty string is never released. Using the same ownership-preserving reader as scene qualification will stop both errors without changing recipient selection or normalization.
Test: First exercise real point_drag.app_at through Linux platform selection and a simulated reparenting Xlib window tree. Compare every XFree argument with the original class and child-array allocations without actually freeing memory. Include class, fallback, missing, empty, duplicate and malformed results. Check the remaining XFree call sites and run Linux guard, scene, pointer and session scenarios. Coordinate an isolated evaluator rerun with the corrected source and no intentional native crash.
Predicts: The original recipient scenario reports mismatched class addresses while tree addresses remain exact. The corrected implementation releases each original allocation once, preserves selection and produces no unsafe native abort during evaluation.
Against: A correct original address set, any leaked or duplicate allocation, a changed selected application, an XFree failure on the corrected worker or inability to reach the corrected reader.
Refs: e7b64ab6, 82dcae23, docs/notebook/2026-12-14-portable-linux-worker.md FWLG2, python/jevdual/linux_guards.py x11_app_at, python/jevdual/linux_x11.py _read_x11_class.

## FWXRU1 · update · 2026-12-14 23:33
Resolves: FWXR1 = held
Observed: Five of the six original simulated app_at cases failed the release comparison. Tree addresses matched. Class buffers were released at the wrong address or skipped when empty. The shared reader passed all seven recipient cases including aliased fields, plus five scene cases. The wider offline suite passed 608 with 31 skipped. The isolated worker at f964cbe8 exercised glide through point_drag.app_at without an abort. The ungranted stage refused desktop_busy and made zero moves. The granted stage reached its endpoint in 72 XTest moves with zero button events. Both documents were unchanged, both bundles verified and no claims remained.
Inferred: ctypes converted the class strings before the old release call. The original address comparison establishes that defect without deliberately provoking a native crash. The remaining XFree calls use original property buffers or child arrays.
Next: Keep both recipient and scene tests when updating the Xlib binding.
Refs: 75dfc13a, 53f8d66d, tests/test_session_scenarios.py test_linux_app_at_releases_class_and_tree_allocations, results/portable-linux-worker-v1-20261214/worker-f964cbe8.json

## FWXRS1 · summary · 2026-12-14 23:33
Established: Both X11 paths now share the class reader and return each distinct non-null class allocation to Xlib once. The simulated frame still resolves its client, and the isolated Mousepad glide passed with the existing custody guard.
Uncertain: The worker measured one move-only route under Openbox. It does not qualify other window managers, clicks or drags. No original native crash was attempted on this second path.
Decision: Retain the original recipient selection and guards. Use the offline address comparison for regression checks.
Refs: FWXRU1, bb2b1868, docs/portable-linux-qualification.md

## FWXRU2 · update · 2026-12-14 23:33
Observed: Correction to FWXRU1. Both worker stages checked the same single scratch document. Its on-disk and accessible contents were unchanged after each stage.
Next: Count this as one paired worker trial.
Refs: scripts/linux/portable_worker.py execute, FWXRS1
