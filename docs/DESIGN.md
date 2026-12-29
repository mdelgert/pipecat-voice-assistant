# Design conventions

The tokens at the top of `client/src/style.css` are the only source of colours and
sizes (the sign-in page in `server/guard.py` repeats the few it needs).

## On/off settings

A setting that is either on or off is a **switch**, never a checkbox:

```html
<label class="switch"><span>Name of the setting</span><input type="checkbox" role="switch"></label>
```

It is a native checkbox, so the label, Space and `disabled` work as usual. Purple
is on, neutral grey is off. Add `card` to the label for a setting with a
description. In `settings.js`, use `toggle(input, label)`.

A checkbox is only for picking several items out of a list: today, only in a
question from a tool server. A server's yes/no question is not a setting: it is a
list with nothing chosen, so the answer is always the person's own.

## Chat modes

There are two: **text** (no capture, nothing spoken) and **voice** (spoken
replies; the microphone mutes and unmutes on its own). Muting never leaves voice
mode, and leaving voice mode never loses the chat or a draft.
