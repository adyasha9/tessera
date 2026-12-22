# Collecting human sessions

**Target:** at least 30 sessions from at least 10 people, 3 sessions each. More people
matters more than more sessions.

This guide works when you and the person are **on the same Wi-Fi**. A relative elsewhere
cannot open these links.

> **WARNING: human sessions are private, and this GitHub repo is public.**
> They are saved in `data/human_sessions.jsonl`, which git ignores. Never:
> - run `git add -f` or `git add --force` on anything in `data/`
> - copy human rows into `data/sessions.jsonl`, the public bot file
> - run `git clean -x`, which deletes ignored files, including this one
> - switch to a branch without this project's `.gitignore`, where the file is unprotected
> - paste rows into an issue, a README, a chat or a screenshot

The trained model, `api/model.joblib`, is private too, because it stores some values taken
from these sessions. Git ignores it. The public repo gets the code, the bot dataset, the
evaluation plan, overall metrics and `model_card.json`. The tradeoff is that others can
rerun the method, but cannot reproduce the exact numbers.

## 1. Start (once per sitting)

1. Connect your Mac and the phones to the same Wi-Fi. Use home Wi-Fi or a personal
   hotspot. Public, hotel and campus networks are unsafe for this and often block it.
2. Stop any Tessera server that is already running (Ctrl+C in its window).
3. In Terminal:

   ```bash
   cd ~/Documents/tessera
   ```
   ```bash
   TESSERA_COLLECT=1 .venv/bin/uvicorn api.main:app --host 0.0.0.0 --port 8000
   ```

   If macOS asks whether to allow incoming connections, choose **Allow**. Leave this
   window open and keep the Mac awake.
4. In a second Terminal window, get your Mac's address:

   ```bash
   ipconfig getifaddr en0
   ```

   It looks like `192.168.1.23`. If nothing prints, try `en1`. It can change, so check it
   each time you start.
5. Test it: on a phone, open `http://192.168.1.23:8000/demo/` with your own address. You
   should see the survey. Do not submit anything.

## 2. Give each person a code

First person `p01`, second `p02`, and so on. A person **keeps the same code** every time,
on every device. Two people never share one.

Keep the list of who has which code on paper, never in this folder.

| Device | Link |
|---|---|
| Phone | `http://192.168.1.23:8000/demo/?collect=p01` |
| Your Mac | `http://localhost:8000/demo/?collect=p01` |

## 3. Say this out loud, before opening the link

> "I'm building a tool that tells real people from bots on web forms. It records how you
> fill in this form: typing speed and pauses, corrections, mouse movement, and how long it
> takes. It does not record what you type or which keys you press. It's saved under a code,
> not your name, and I'll use it to train and test my project. I may publish the overall
> results, like how often it was right, but I won't publish your recorded sessions. It's
> your choice, and you can stop at any time. If you change your mind, tell me and I'll
> remove your sessions from the training data. Is that okay?"

Only continue after a clear yes. Adults only. Translate it if that is easier for them.

## 4. Record a session

1. Explain everything first, **then** open the link. The timer starts when the page loads.
2. Check that the blue "Training data" box shows **their** code. No box means the session
   will not be saved.
3. Let them fill it in alone, at their normal pace. Do not help, hurry, or type for them.
4. Any answers are fine, in any language. Ask for real sentences in questions 4 and 5.
5. After Submit, the page must say **"Thanks! Session saved under p01."**
6. For the next session, reload the page. Ask for different answers each time.

If the same session is sent twice, only one copy is kept: a session whose values all match
an existing row is skipped. No ID is stored to do this.

Never submit test or joke entries in collect mode, and never run the bots with a `p` code.

## 5. Who to include

| Group | Target |
|---|---|
| Everyone | 30+ sessions, 10+ people |
| On phones | at least 10 sessions (one third), from several people |
| Fast typists on a computer | 2 or more people |
| Keyboard only, no mouse or trackpad | 2 or more people |
| Slow or occasional typists | 2 or more people |

One person can cover several groups, for example two sessions on a phone and one on the Mac.

**Keyboard only:** open the link for them, then hands off the trackpad. Tab moves to the
next field, the arrow keys choose an option in question 3, and Tab then Enter submits.

## 6. Check your progress

Total human sessions:

```bash
grep -c '"label": 1' data/human_sessions.jsonl
```

Sessions per person (the number of lines is the number of people):

```bash
grep -o '"source": "p[0-9]*"' data/human_sessions.jsonl | sort | uniq -c
```

Sessions without a mouse, which means phones and tablets:

```bash
grep -c '"mouse_available": false' data/human_sessions.jsonl
```

After each sitting, make a backup outside the project. Git does not back this file up, so
this is the only other copy. Keep it off shared or public folders.

```bash
cp data/human_sessions.jsonl ~/Desktop/tessera-human_sessions-backup.jsonl
```

## 7. If something goes wrong

| Problem | Fix |
|---|---|
| Phone cannot open the page | Same Wi-Fi? Address still right? Server window still open? Turn off VPN and mobile data on the phone. Otherwise, use a hotspot. |
| "Not saved: collect mode is off" | Restart the server with `TESSERA_COLLECT=1`, as in step 1. |
| "Collect mode needs a code like p01" | Fix the end of the link: `?collect=p01`. |
| "Something went wrong" | Reload the page. If it happens again, stop and look at the server window. |
| Someone wants their data removed | Run the command below with their code, and remove them from any backup too. |

```bash
sed -i '' '/"source": "p07"/d' data/human_sessions.jsonl
```

## 8. Finish

Press Ctrl+C in the server window. While it runs, anyone on that Wi-Fi can reach it.

`data/human_sessions.jsonl` holds only features, a label and the code. The scoring database,
`data/tessera.db`, also records when each form was submitted. Git ignores both. Never share
either one.

Before every push, run this check. It must end with `OK`. If it does not, do not push:

```bash
.venv/bin/python -m unittest tests.test_dataset
```
