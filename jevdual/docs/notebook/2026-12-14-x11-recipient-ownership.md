# X11 recipient lookup and native buffer ownership

## FWXR1 · prediction · 2026-12-14 23:29
Hypothesis: The separate Linux recipient path used by point_drag.app_at still converts XGetClassHint results through c_char_p. XFree then receives a Python buffer's address, and a non-null empty string is never released. Using the same ownership-preserving reader as scene qualification will stop both errors without changing recipient selection or normalization.
Test: First exercise real point_drag.app_at through Linux platform selection and a simulated reparenting Xlib window tree. Compare every XFree argument with the original class and child-array allocations without actually freeing memory. Include class, fallback, missing, empty, duplicate and malformed results. Check the remaining XFree call sites and run Linux guard, scene, pointer and session scenarios. Coordinate an isolated evaluator rerun with the corrected source and no intentional native crash.
Predicts: The original recipient scenario reports mismatched class addresses while tree addresses remain exact. The corrected implementation releases each original allocation once, preserves selection and produces no unsafe native abort during evaluation.
Against: A correct original address set, any leaked or duplicate allocation, a changed selected application, an XFree failure on the corrected worker or inability to reach the corrected reader.
Refs: e7b64ab6, 82dcae23, docs/notebook/2026-12-14-portable-linux-worker.md FWLG2, python/jevdual/linux_guards.py x11_app_at, python/jevdual/linux_x11.py _read_x11_class.
