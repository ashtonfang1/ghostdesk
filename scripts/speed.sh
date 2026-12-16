#!/bin/zsh
# GhostDesk monitor-session speed defaults (speed.sh)
# Runs as the isolated monitor user inside its own Aqua session.
# Cuts visual-effect and animation work so the virtual display and the
# Screen Sharing encoder spend CPU on your apps instead of the desktop.
# Safe to run repeatedly. Never touches the primary user's session.

# Less compositing and motion in apps, menus, Dock and Mission Control.
defaults write com.apple.universalaccess reduceTransparency -bool true >/dev/null 2>&1 || true
defaults write com.apple.universalaccess reduceMotion -bool true >/dev/null 2>&1 || true

# Skip window open/close and resize animations.
defaults write NSGlobalDomain NSAutomaticWindowAnimationsEnabled -bool false >/dev/null 2>&1 || true
defaults write NSGlobalDomain NSWindowResizeTime -float 0.001 >/dev/null 2>&1 || true

# Calm the Dock and Spaces (fewer full-screen animations for the encoder to send).
defaults write com.apple.dock launchanim -bool false >/dev/null 2>&1 || true
defaults write com.apple.dock expose-animation-duration -float 0.1 >/dev/null 2>&1 || true
defaults write com.apple.dock workspaces-swoosh-animation-off -bool true >/dev/null 2>&1 || true
defaults write com.apple.dock autohide-time-modifier -float 0.1 >/dev/null 2>&1 || true
defaults write com.apple.dock magnification -bool false >/dev/null 2>&1 || true
defaults write com.apple.dock mru-spaces -bool false >/dev/null 2>&1 || true

# Stage Manager adds live thumbnails and animations; keep it off in monitors.
defaults write com.apple.WindowManager GloballyEnabled -bool false >/dev/null 2>&1 || true

# Restart the UI agents so they read the new defaults now.
killall Dock >/dev/null 2>&1 || true
killall SystemUIServer >/dev/null 2>&1 || true
killall WindowManager >/dev/null 2>&1 || true
exit 0
