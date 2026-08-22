# GitHub Publishing Guide for Reneta

This repository is ready for GitHub publication once the target GitHub account is created and verified.

## What still requires manual action

GitHub account creation cannot be fully automated here because GitHub requires interactive email verification and login approval for the new account.

Required manual steps:

1. Create the GitHub account using `developer@stratabiolab.com`
2. Verify the GitHub email
3. Complete the first login
4. Run `gh auth login` on this machine

## Local commands after login

```bash
cd /Volumes/T7/Strata/strara_bio_platform
git init
git add .
git commit -m "Initial Reneta repository snapshot"
gh repo create reneta --private --source=. --remote=origin --push
```

If you want a public repository, replace `--private` with `--public`.

## Recommended repository settings

- Repository name: `reneta`
- Short description: `Biomedical AI workspace with chat, MCP tool discovery, file-assisted analysis, and structured reasoning.`
- Homepage: your production frontend URL
- About topics: `biomedical-ai`, `mcp`, `fastapi`, `react`, `cloud-run`

## Contributors

I cannot add my own GitHub account as a contributor because I do not have a user-controlled GitHub identity available in this workspace.

Once the repository exists, add collaborators with:

```bash
gh repo edit --add-topic biomedical-ai --add-topic mcp --add-topic fastapi --add-topic react --add-topic cloud-run
```

For human collaborators, add them from the GitHub repository settings page or with organization access controls if the repo is moved under a team account.
