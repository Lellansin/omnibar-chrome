# omnibar-chrome

A standalone, zero-dependency **Google Chrome Tabs & History** workflow plugin for [OmniBar](https://github.com/Lellansin/OmniBar).

## Triggers

| Keyword | Title | Description |
| --- | --- | --- |
| `c <query>` | Chrome Tabs | Fuzzy search open Chrome tabs across all windows & profiles and focus the exact tab/window |
| `o <query>` | Chrome History | Fuzzy search Chrome browsing history across all profiles sorted strictly newest-to-oldest |

## Keyboard Shortcuts in OmniBar Launcher

- `↩` / `⌘1`–`⌘9` — Focus the selected open Chrome tab (`c `) or open the selected history page in its profile (`o `)
- `⌘↩` — Copy the URL to the clipboard

## Requirements

- [OmniBar](https://github.com/Lellansin/OmniBar) (`requireSpace`, `debounceMs`, `preserveOrder`, `dismissImmediately` workflow support)
- **Google Chrome**
- macOS **Python 3** (`/usr/bin/python3`, standard library only — zero external packages)
- **Automation** permission for OmniBar → Google Chrome & System Events (prompted automatically on first `c ` tab search/switch)

## Installation

```bash
git clone https://github.com/Lellansin/omnibar-chrome.git
cd omnibar-chrome
./install.sh
```

Or copy `workflow.json` and `chrome.py` directly into `~/Library/Application Support/OmniBar/workflows/chrome/`, then click **Reload** in **OmniBar Settings → Extensions**.

## License

MIT
