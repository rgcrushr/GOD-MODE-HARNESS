# Cloud Cat ♡ — Mobile Edition

Chat with your own Ollama model from your iPhone, even away from home.

## 1. Get your PC ready

- Install [Python 3.10+](https://www.python.org/downloads/windows/) if needed. Check **Add Python to PATH** during installation.
- Install [Ollama](https://ollama.com/download/windows) if needed. Use your own installed model.
- Install [Tailscale](https://tailscale.com/download) on your PC and sign in.

Extract the ZIP, open the folder and run **Start Ollama.bat**, then **launch.bat**.

In Cloud Cat, open **Settings**, enter your model's name, check **Enable Mobile Access** and click **Save & Done**.

## 2. Connect your iPhone

1. Download Tailscale from the App Store.
2. Sign in with the same account you used on your PC.
3. Allow the VPN when asked and turn Tailscale on.

## 3. Start the mobile server

Double-click **Start Mobile Server.bat** on your PC.

The first time, Tailscale may ask you to enable HTTPS. Open the link it shows, enable **HTTPS certificates**, and run the BAT again if needed. Tailscale may make your device name visible in public certificate records. Leave **Funnel** off; your connection should stay private.

Copy the HTTPS address shown in the server window.

## 4. Open Cloud Cat on your phone

1. Open that HTTPS address in Safari.
2. Tap Share → **Add to Home Screen**, then open the new Cloud Cat icon.
3. On your PC, open Cloud Cat Settings and find the **New-device code**.
4. Enter the code on your phone and tap **Connect**.
5. Return Cloud Cat on your PC to Chat.

You're done! Your phone remembers the pairing.

## Using it again

Keep your PC awake with Ollama, Cloud Cat and the mobile server running. Make sure Tailscale is connected on both devices, then open Cloud Cat on your phone. No new pairing code is needed.

To stop mobile access, press Ctrl+C in the mobile server window.

## Need help?

- **Phone won't connect?** Check Tailscale on both devices and use the exact HTTPS address shown on your PC.
- **Send button greyed out?** Return the PC app to Chat and wait for any current task to finish.
- **Wrong model name?** Open CMD on your PC, type `ollama list` and copy your model's name into Settings.

Pair only your own trusted devices. Cloud Cat can edit your project files, so keep backups and use a dedicated project folder. Run it as a normal Windows user, not as administrator. If you lose your phone, use **Reset pairings** in desktop Settings.

Already using Cloud Cat? Back up your existing folder, then replace the program files without deleting your saved settings or project data.
