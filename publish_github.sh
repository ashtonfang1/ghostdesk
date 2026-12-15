#!/bin/zsh
set -e

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$REPO_DIR"

VISIBILITY="--public"
REPO_NAME="ghostdesk"
DESCRIPTION="A separate, zero-interference virtual second monitor and GUI workspace for macOS, controlled from your terminal."
TOPICS=(macos virtual-display screen-sharing gui-automation ai-agents computer-use developer-tools apple-silicon)

while [ $# -gt 0 ]; do
  case "$1" in
    --private)
      VISIBILITY="--private"
      shift
      ;;
    --public)
      VISIBILITY="--public"
      shift
      ;;
    --name)
      REPO_NAME="$2"
      shift 2
      ;;
    *)
      echo "Usage: ./publish_github.sh [--public|--private] [--name <repo-name>]"
      exit 1
      ;;
  esac
done

if [ ! -d ".git" ]; then
  git init -b main
fi

git add -A

# Safety check: refuse to publish tracked secrets or private profile files.
SENSITIVE_TRACKED="$(git ls-files | grep -E '(^|/)(\.env(\..*)?|profile\.json|worker\.env|.*\.(pem|key))$' || true)"
if [ -n "$SENSITIVE_TRACKED" ]; then
  echo "Refusing to publish: these sensitive files are tracked by git:"
  echo "$SENSITIVE_TRACKED"
  echo "Remove them from git and add them to .gitignore first."
  exit 1
fi

if ! git diff --cached --quiet; then
  git commit -m "Update GhostDesk"
fi

if git remote get-url origin >/dev/null 2>&1; then
  echo "Pushing to existing remote 'origin' ($(git remote get-url origin))..."
  git push -u origin HEAD
else
  if ! command -v gh >/dev/null 2>&1 || ! gh auth status >/dev/null 2>&1; then
    echo "GitHub CLI is not installed or not signed in."
    echo ""
    echo "To publish automatically with GitHub CLI:"
    echo "  brew install gh && gh auth login"
    echo "  ./publish_github.sh $VISIBILITY --name $REPO_NAME"
    echo ""
    echo "Or create an empty repo on https://github.com/new and run:"
    echo "  git remote add origin https://github.com/<your-username>/$REPO_NAME.git"
    echo "  git push -u origin main"
    exit 1
  fi
  gh repo create "$REPO_NAME" "$VISIBILITY" --source=. --remote=origin --push --description "$DESCRIPTION"
fi

if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
  TOPICS_CSV="${(j:,:)TOPICS}"
  gh repo edit --description "$DESCRIPTION" --add-topic "$TOPICS_CSV" >/dev/null 2>&1 || true
fi

echo "Published '$REPO_NAME' to GitHub!"
