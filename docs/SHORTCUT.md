# iPhone Shortcut: Siri and Apple Watch

You can talk to the butler through Siri or your Apple Watch with a Shortcut that sends your words to the box over HTTP. It only works on your home Wi-Fi, because the butler does not accept connections from outside your network. Away from home, use the Telegram bot.

## Find the box IP

In Termux on the box:

```bash
python ~/tv-butler/tools/detect.py
```

It prints the IP address, something like `192.168.1.50`. In your router, give the box a fixed IP (a DHCP reservation) so the address does not change.

Check from any computer on the same Wi-Fi:

```bash
curl http://192.168.1.50:8099/ping
```

## Build the Shortcut

Open the Shortcuts app on the iPhone, tap +, and name it "Tell my TV". Add these actions in order:

1. Dictate Text.
2. Get Contents of URL.
   - URL: `http://<box-ip>:8099/say` (use your real IP)
   - Show More > Method: POST
   - Request Body: JSON
   - Add a field: key `text`, type Text, value = the Dictated Text variable.
3. Get Dictionary Value. Get "Value" for key `reply` in the Contents of URL.
4. Show Result. Use the Dictionary Value.
5. Open the Shortcut details (the i button) and turn on "Show on Apple Watch".

## Use it

- Say "Hey Siri, Tell my TV", wait for the prompt, then say "play lofi".
- On Apple Watch, open the Shortcuts app and tap "Tell my TV", or add it as a complication.

The reply shows on screen. The TV does the thing and may roast you out loud.

## If it fails

- "Could not connect": phone and box are on different Wi-Fi networks, or the box IP changed.
- Nothing happens: check that the butler is running on the box with `sh ~/tv-butler/start.sh status`.
- iOS asks for permission to reach the local network the first time. Allow it.
- Siri mishears Russian: set the Dictate Text language to Russian in the action.
