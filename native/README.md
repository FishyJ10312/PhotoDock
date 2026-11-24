# PhotoDock system folder chooser

The included `PhotoDockFolderPicker.app` is a small, on-demand AppKit helper, not the PhotoDock product installer. The Python service starts it only after a local, session-authenticated user request. It returns one directory or a cancellation result through stdout, never loads the database, reads photos, or saves configuration. Library/NAS targets allow the system's New Folder action; card and relink sources do not.

The helper is universal arm64/x86_64, targets macOS 13+, uses system AppKit/Foundation, and is locally ad-hoc signed. Actual panel selection, New Folder, and cancellation were tested on this Apple Silicon Mac. Intel execution, Apple Developer signing, notarization and distribution are not claimed.

A compiled helper is included so source users do not need a compiler. Developers can rebuild only this component with `sh native/build-folder-picker.sh` using Apple's Command Line Tools. Keep the entire `native/` directory when copying the source trial. The macOS installer builder compiles and signs the app under `Contents/Helpers`; build469 is the first candidate with this component.
