# Recipe: fill a multi-field form end to end

This recipe uses the bundled demo app (`tools/demo_app.ps1`), a deterministic WPF window, so you can practise the snapshot, act, verify loop without touching a real application. The form has a task title text box, a priority combo box, a category radio group, a notify check box, and **Add task** and **Clear** buttons.

The point of the recipe is the shape of the work, not the demo app itself: take a snapshot, act on one field at a time using refs from the latest snapshot, then verify from a fresh snapshot instead of assuming the submit worked.

## 1. Start the demo app

```powershell
powershell -ExecutionPolicy Bypass -File tools\demo_app.ps1
```

## 2. Find the window and take a snapshot

Call `list_windows` first and note the `window_id` of the demo app window. Then call `snapshot` for that window and read the result before acting. The read tool is named `snapshot`, not `observe`.

```json
{"tool": "list_windows", "arguments": {}}
```

```json
{"tool": "snapshot", "arguments": {"window_id": "<window_id from list_windows>"}}
```

In the snapshot, find the refs for:

| Field | Control to look for |
| --- | --- |
| Task title | the text box next to the task title label |
| Priority | the priority combo box |
| Category | the radio button for the category you want |
| Notify | the notify check box |
| Submit | the **Add task** button |

Refs belong to the snapshot that produced them. Every `act` call returns a fresh snapshot and expires the refs from before it, so take each next ref from the snapshot returned by the previous `act` call. Do not carry refs over from an earlier snapshot.

If a name matches more than one control, do not guess. Narrow the match by control type and by nearby labels in the tree, and prefer the control inside the form you are filling. If it is still ambiguous, take another snapshot or ask the user which control they mean.

## 3. Fill the fields one act call at a time

`act` performs one action per call. Its arguments are top level fields such as `kind`, `ref` and `text`. There is no `actions` array and no batch support, so each field needs its own `act` call, using a ref from the latest snapshot.

First, set the task title. Replace the `ref` with the task title ref from your snapshot:

```json
{"tool": "act", "arguments": {"kind": "set_value", "ref": "<task title ref>", "text": "Review the release notes"}}
```

That call returns a fresh snapshot. From that snapshot, take the priority combo box ref and click it to expand the combo box:

```json
{"tool": "act", "arguments": {"kind": "click", "ref": "<priority combo box ref>"}}
```

From the fresh snapshot that call returns, find the priority item you want, for example **High**, and use `click` or `select` on that item's own ref:

```json
{"tool": "act", "arguments": {"kind": "select", "ref": "<High item ref>"}}
```

Notes on `select`: it invokes SelectionItemPattern on the referenced node. It does not accept item text, any `text` you pass is ignored, and it fails on a ComboBox node itself. That is why the combo box is expanded first and the item is then acted on by its own ref.

Next, from the fresh snapshot returned by the previous call, click the category radio button:

```json
{"tool": "act", "arguments": {"kind": "click", "ref": "<category radio ref>"}}
```

Then, again using a ref from the snapshot just returned, set the notify check box:

```json
{"tool": "act", "arguments": {"kind": "check", "ref": "<notify check box ref>"}}
```

Notes on the other actions:

- `set_value` writes the text box value using its `text` field.
- `click` on a radio button selects that option.
- `check` sets a check box to the checked state, and `uncheck` clears it. Prefer these over `toggle`, which flips whatever state the box is in and is easy to get wrong if the snapshot is out of date.

Do not submit yet. Keeping the submit as its own later step makes it easier to verify the field values before anything is committed.

## 4. Verify the field values before submitting

Read the snapshot returned by the last `act` call, or take a fresh `snapshot`, and confirm it shows the values you set: the task title text, the selected priority, the selected category, and the notify check box state. This snapshot also gives you the current **Add task** ref for the submit step.

If a value did not stick, fix that one field with its own `act` call, using a ref from the latest snapshot, and check the snapshot that call returns.

## 5. Submit

```json
{"tool": "act", "arguments": {"kind": "click", "ref": "<Add task button ref>"}}
```

Use the **Add task** ref from the most recent snapshot.

## 6. Verify the result

Read the snapshot returned by the submit call, or take a fresh `snapshot`, and check the result area of the window for the new task. The task should appear with the title, priority, and category you entered. Treat the submit as successful only when a fresh snapshot shows it. A successful `act` response on its own is not proof that the application accepted the form.

If the task is not there, read the snapshot for a validation message or an unchanged form, correct the field it points at, and submit again. If the window changed shape, for example a dialog opened, handle that dialog from the new snapshot instead of reusing old refs.

## Troubleshooting

- **Stale ref:** refs expire after each `act` call, and a control may also move, close, or be rebuilt. Take a fresh `snapshot` and use the new refs. Never retry an action with a ref from an older snapshot.
- **Ambiguous match:** two controls share a name. Use the control type and the surrounding labels to pick the right one, or ask the user. Guessing can fill or submit the wrong form.
- **Value did not stick:** some controls only commit a value after losing focus. Check the snapshot returned by the `act` call, then set the value again or click into the field first and retry, each as its own `act` call with a current ref.
- **Select failed on the combo box:** `select` invokes SelectionItemPattern on the referenced node, ignores `text`, and fails on a ComboBox node itself. Expand or click the combo box, take a fresh snapshot, then use `click` or `select` on the item's own ref.
- **Check box in the wrong state:** use `check` or `uncheck` to set the state you want. `toggle` flips the current state, so it depends on the snapshot still being accurate.
- **Nothing changed after submit:** look for a validation message in the fresh snapshot before retrying, so you do not create a duplicate entry.
