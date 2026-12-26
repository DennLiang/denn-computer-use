# Recipe: fill a multi-field form end to end

This recipe uses the bundled demo app (`tools/demo_app.ps1`), a deterministic
WPF window, so you can practise the observe, act, verify loop without touching
a real application. The form has a task title text box, a priority combo box,
a category radio group, a notify check box, and **Add task** and **Clear**
buttons.

The point of the recipe is the shape of the work, not the demo app itself:
observe once, batch the field actions, then verify from a fresh snapshot
instead of assuming the submit worked.

## 1. Start the demo app

```powershell
powershell -ExecutionPolicy Bypass -File tools\demo_app.ps1
```

## 2. Observe the window

Call `observe` and read the snapshot before acting. Note the `ref` for each
control you need. Refs are snapshot-scoped, so use the refs from this snapshot
and do not carry refs over from an earlier one.

```json
{"tool": "observe", "arguments": {}}
```

In the snapshot, find the refs for:

| Field | Control to look for |
| --- | --- |
| Task title | the text box next to the task title label |
| Priority | the priority combo box |
| Category | the radio button for the category you want |
| Notify | the notify check box |
| Submit | the **Add task** button |

If a name matches more than one control, do not guess. Narrow the match by
control type and by nearby labels in the tree, and prefer the control inside
the form you are filling. If it is still ambiguous, observe again with a
smaller scope or ask the user which control they mean.

## 3. Fill the fields in one batch

Send the field actions together in a single `act` call. Replace each `ref`
below with the ref from your snapshot.

```json
{
  "tool": "act",
  "arguments": {
    "actions": [
      {"kind": "set_value", "ref": "<task title ref>", "text": "Review the release notes"},
      {"kind": "select", "ref": "<priority ref>", "text": "High"},
      {"kind": "click", "ref": "<category radio ref>"},
      {"kind": "check", "ref": "<notify check box ref>"}
    ]
  }
}
```

Notes on the actions:

- `set_value` writes the text box value directly, using its `text` field. It
  is the reliable choice for a text field, because it does not depend on
  keyboard focus.
- `select` chooses a combo box item by its visible text, also passed in
  `text`. Use the exact item text from the snapshot. If the item is not
  listed, observe again after opening the combo box rather than typing a
  value it may not accept.
- `click` on a radio button selects that option.
- `check` sets a check box to the checked state, and `uncheck` clears it.
  Prefer these over `toggle`, which flips whatever state the box is in and
  is easy to get wrong if the snapshot is out of date.

Do not submit in the same batch. Keeping the submit separate makes it easier
to verify the field values before anything is committed.

## 4. Verify the field values before submitting

Observe again and confirm the snapshot shows the values you set: the task
title text, the selected priority, the selected category, and the notify
check box state. This fresh snapshot also gives you current refs for the
submit step, which matters because refs from the first snapshot may now be
stale.

If a value did not stick, fix that one field and observe again rather than
resubmitting the whole batch blindly.

## 5. Submit

```json
{
  "tool": "act",
  "arguments": {
    "actions": [
      {"kind": "click", "ref": "<Add task button ref>"}
    ]
  }
}
```

Use the **Add task** ref from the most recent snapshot.

## 6. Verify the result

Observe once more and check the result area of the window for the new task.
The task should appear with the title, priority, and category you entered.
Treat the submit as successful only when the fresh snapshot shows it. A
successful `act` response on its own is not proof that the application
accepted the form.

If the task is not there, read the snapshot for a validation message or an
unchanged form, correct the field it points at, and submit again. If the
window changed shape, for example a dialog opened, handle that dialog from
the new snapshot instead of reusing old refs.

## Troubleshooting

- **Stale ref:** the control moved, closed, or was rebuilt after your last
  snapshot. Observe again and use the new refs. Never retry an action with a
  ref from an older snapshot.
- **Ambiguous match:** two controls share a name. Use the control type and
  the surrounding labels to pick the right one, or ask the user. Guessing can
  fill or submit the wrong form.
- **Value did not stick:** some controls only commit a value after losing
  focus. Observe to confirm the state, then set the value again or click into
  the field first and retry.
- **Check box in the wrong state:** use `check` or `uncheck` to set the state
  you want. `toggle` flips the current state, so it depends on the snapshot
  still being accurate.
- **Nothing changed after submit:** look for a validation message in the
  fresh snapshot before retrying, so you do not create a duplicate entry.
