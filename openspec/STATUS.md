# Status of the public server

Written on 2026-12-17. The five changes in `openspec/changes/` belong together. Their order is `async-http-server`, `oauth-sign-in`, `hetzner-deployment`, `usage-limits`, `chrome-extension-server-input`.

## Where the work stopped

The code of all five changes is written and tested on the developer's computer. Nothing is committed yet. Nothing runs on the internet yet.

The open tasks are the unchecked lines in the five `tasks.md` files. This command lists them:

```bash
grep -n "\[ \]" openspec/changes/*/tasks.md
```

An independent review found nine problems. All nine are fixed. Each fix in the program has a test.

## What was not tested

- The sign-in with the real Google service. The tests use a simulated Google.
- The script and the cloud-init file on a real Hetzner machine. They were tested with a simulated `hcloud` and in an Ubuntu container.
- The two new GitHub workflows. They run for the first time after a push.
- The new version of the Chrome extension in a real Chrome. The tests use simulated Chrome functions and the real public server.
- The connection with the Claude apps and with ChatGPT.

## Edge TTS

The project owner changed `src/ankify/tts/edge_tts.py` in a separate session. That change is the commit `keep the deck when edge tts gives no audio for some texts`. This work is placed on top of that commit. `edge_tts_adapter.py` connects the class `EdgeTTSSingleLanguageClient` of that file with the new code. If that class gets another name or another interface, the adapter must change too.

On 2026-12-17 Edge TTS returned no audio in many calls with its default English voice. Since that commit the client repeats such a call. A text that still gets no audio stays silent, and the deck is built with all its cards. The tool result lists the silent texts.

This work changes `edge_tts.py` in one point. The client counts the failed texts in a row over all calls of `synthesize`, because the adapter calls it once per text. `TTSManager` asks every TTS client for an object for one deck (`for_one_deck`). The Edge TTS adapter returns a new object, so the count belongs to one deck.

## What the project owner must decide

1. **The way of sign-in.** Google sign-in is built, but only as a provisional choice. The alternative is a hosted sign-in service. See `changes/oauth-sign-in/design.md`. The project owner wanted an explanation of OAuth before this decision.
2. **The answers to the other open questions.** They are in the part "Decisions" of each `design.md`. Examples: a day is a calendar day in UTC, a failed deck counts for the limit, a connected Chrome extension writes no files.
3. **The domain.**
4. **Backup and privacy policy**, before other people use the Chrome extension with the public server.

## What comes next

1. Read the changes and commit them. The workflow `Build image` starts with the push to `main`.
2. Decide the way of sign-in. For Google, create the OAuth client and test the sign-in on the developer's computer. `README.md` describes the start of the public server.
3. Create the Hetzner account, buy the domain and follow `deployment/README.md`.
4. Move the Azure Speech resource to the paid tier and check the price on the invoice.
5. Test with the Claude apps, and then remove the fixed list of accounts (task 4.2 of `usage-limits`).
6. Archive a change with `openspec archive <name>` when all its tasks are done. Archive them in the order from above, because later changes modify the specs of earlier ones.
