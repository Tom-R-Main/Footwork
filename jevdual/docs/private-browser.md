# Private sign-in before a browser session

Use this handoff when an operator must sign in before a walkthrough. It opens a
fresh incognito Chrome profile. The operator controls sign-in. Footwork does not
start a browser driver, inspect tabs, collect a page snapshot, or take a screenshot
during setup.

The operator must stop every external recorder and screen share first. The
`--recording-stopped` flag is their confirmation. Footwork cannot stop or verify a
recorder in another application. Keep recording off until the private workspace
has been approved and the new session has started. Never send a password, one-time
code, login link or token to Footwork.

## Operator steps

1. Stop recording. Run the following to open a blank private window.

   ```sh
   footwork --json private-browser open --recording-stopped
   ```

   Keep the returned ID. To see its recorded state without inspecting the browser,
   run `footwork --json private-browser status ID`.

2. In that new window, navigate and sign in manually. Leave only the intended
   workspace tab open. Close other tabs and windows, including those used for
   authentication. Confirm that any visible workspace information may be captured
   in the walkthrough or stored in session observations.

3. Replace `ID` and the example origin below. Granting authorizes a technical
   inspection of the selected workspace. Supply the exact HTTPS origin, including
   any non-default port. Numeric loopback HTTP is also supported for local testing.

   ```sh
   footwork --json private-browser grant ID \
     --origin https://workspace.example --approve-workspace
   ```

   A workspace with a query, fragment, embedded frame, password input or detected
   sign-in field is refused. Return to the intended workspace manually. A failed
   initial inspection leaves setup unapproved.

4. Start the authorized session in a fresh directory. The holder attaches to the
   existing document. It cannot launch a replacement browser or navigate to a
   different page. The holder must be enabled. Omit `--url` and `--authority`.

   ```sh
   export FOOTWORK_SESSION="$PWD/workspace-take"
   footwork start "Show the activity panel" --browser --private-grant ID \
     --mode exclusive_desktop --pointer-motion filmed --performance-profile presenter
   ```

   Start recording only after the command succeeds and the workspace has been
   reviewed. The browser holder consumes the grant once. A missing or retired
   holder cannot be replaced using the same approval.

5. Stop recording before leaving the workspace. Withdraw access explicitly.

   ```sh
   footwork --json private-browser withdraw ID
   ```

   Withdrawal revokes access first and then tries to close only that verified
   private Chrome process. Check `browser_closed`. If false, the operator should
   close the private window manually. After a verified close, Footwork attempts
   to remove its disposable profile. A small private record of revocation remains.
   Withdrawal is independent of the normal session handoff or release of a
   desktop reservation.

## What the boundary covers

The grant binds the Chrome root process, start time, private profile, loopback
endpoint, browser context, page ID, main frame, document loader, root node and
origin. Each authorized holder request checks the document before work and again
before returning data. Filmed typing and scrolling recheck access between bursts.
The separate surface inspector and standalone coordinate gestures cannot borrow
the grant. Use a regular `footwork look` to observe the authorized workspace.
The supported scope is one visible tab in one workspace. Same-document route
changes can remain in scope. Reloading, replacing the document, adding a tab or
showing a detected password field ends access when observed. A later return to
the previous page cannot restore revoked access. If access ends during a send,
inspect the result manually. Do not replay the operation.

The consented session can record workspace text, labels, field values and actions.
Footwork withholds its session screenshots, drops adjacent-tab metadata, and
discards private holder diagnostics. A sign-in form in a closed shadow tree, a
custom-drawn secret, or sensitive data displayed as ordinary workspace content
cannot be reliably classified. Inspect the page before consenting. The checks
span separate browser calls and cannot exclude a transient change between them.
A driver operation already in flight can finish after withdrawal.

Chrome exposes its debugging endpoint on loopback even while the operator signs
in. Use a trusted local host. This mechanism assumes cooperative processes on the
same machine. It cannot protect against another program with local browser or
screen access.

## Verification

From `jevdual/`, use the existing environment and an installed Chrome.

```sh
JEVDUAL_BROWSER_TESTS=1 uv run --no-sync pytest -q tests/test_private_browser.py
```

The tests use a disposable headless profile and synthetic controls on numeric
loopback. They cover process, tab and document drift, redaction, explicit
withdrawal, an interrupted wheel burst, and a simulated CLI start and rebind.
They do not sign in to any service or qualify an external recorder.
