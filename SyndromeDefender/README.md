# Syndrome Defender: Unity game

Unity **6000.6.11f1** (Unity 6). Built-in render pipeline, uGUI, classic Input Manager.

## Run it
1. Start the backend first (see `../backend/README.md`):
   ```bash
   cd backend && source .venv/bin/activate && uvicorn syndrome_defender.server:app --reload --port 8000
   ```
2. Unity Hub → **Add → Add project from disk** → choose this `SyndromeDefender` folder.
3. Open `Assets/Scenes/Main.unity` (or menu **Syndrome Defender → Open Main Scene**) and press **Play**.

Pressing Play in *any* scene also works: `Bootstrap.cs` spawns the game automatically.

## Controls
| Input | Action |
|---|---|
| Left-click qubit | Mark correction (X; or cycle X → Z → Y in the "Full Storm" level) |
| Right-click qubit | Clear it |
| Space / Enter | Submit, then next round |
| Backspace / C | Clear all marks |
| Esc | Back to menu |

## Code map (`Assets/Scripts`)
| File | Job |
|---|---|
| `Api/ApiModels.cs` | C# classes matching the backend JSON |
| `Api/BackendClient.cs` | HTTP GET/POST to `http://127.0.0.1:8000` |
| `Game/GameManager.cs` | Menu, levels, rounds, scoring, result text, Threshold Lab chart |
| `Game/BoardView.cs` | Draws qubits and checks, handles clicks, reveal visuals |
| `Game/SpriteFactory.cs` | Generates circle/square/half-disc sprites in code (swap for real art later) |
| `Game/Palette.cs` | All colours in one place |
| `UI/UIFactory.cs` | Helpers that build the UI from code (no prefabs, so fewer merge conflicts) |
| `Game/Bootstrap.cs` | Starts the game in any scene |
| `Game/AutoPlayTest.cs` | Automatic smoke test with screenshots (see below) |
| `Editor/ProjectSetup.cs` | Menu: create scene, build macOS app, open backend docs |

## Build & automatic test
Menu **Syndrome Defender → Build macOS App** creates `Builds/macOS/SyndromeDefender.app` (git-ignored).

The automatic test plays a few steps by itself and saves screenshots, then quits (backend must be running):
```bash
"Builds/macOS/SyndromeDefender.app/Contents/MacOS/Syndrome Defender" -screen-fullscreen 0 -autoplaytest /tmp/shots
```

## Ideas for the team
- Real art: replace `SpriteFactory` sprites in `BoardView` with your own.
- Sound + particles when a check goes dark or the qubit is saved/lost.
- Tutorial level with arrows pointing at the first lit check.
- Timer mode: correct before the next noise wave arrives.
- Show the logical operator (a full row/column) when a logical error happens.
