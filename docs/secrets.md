# Secrets: which key opens what, and where it lives

Secrets are in git, encrypted. SOPS encrypts the values of a `secrets.enc.env`; age is the kind of key it uses.

An age key is a pair:

- the **public key** (`age1…`) only locks. It is in `.sops.yaml`, safe to publish. Anyone with the repo can add a secret.
- the **private key** (`AGE-SECRET-KEY-…`) unlocks. It is a line in a file, on one machine, and never leaves it.

A file is locked for every public key in `.sops.yaml` at the time it was saved. Any one of the matching private keys opens it.

## One key per machine

| Key | Private key is in | Opens | Why it exists |
|---|---|---|---|
| `mac` | `~/Library/Application Support/sops/age/keys.txt` on the Mac, or `~/.config/sops/age/keys.txt` | hanok, Plouf, family-media | I edit secrets there |
| `work` | `~/.config/sops/age/keys.txt` on the work laptop | hanok | the same, from work |
| `docker-host` | `/root/.config/sops/age/keys.txt` | hanok, Plouf | `scripts/up.sh` and Plouf's deploys read secrets |
| NAS | next to the family-media stack on the NAS | family-media | its stack reads its secrets |
| `recovery` | **Bitwarden only**, on no machine | everything | the day every machine above is gone |

Rules:

- A private key is never copied to another machine. A new machine gets a new key.
- Bitwarden holds the recovery key, and nothing else from this table. A lost machine key is replaced, not restored.
- Agents, CI and guests other than docker-host have no key. An agent that needs a secret gets its own token, in its own `.env`.
- Losing a machine key costs ten minutes, as long as another key opens the same repositories. Check that before wiping a machine (below).

## Before wiping or retiring a machine

Its key must not be the last one. In each repository, on another machine that has a key:

```bash
sops --decrypt stacks/ntfy/secrets.enc.env >/dev/null && echo "I can open this without the other machine"
```

## Add a machine

1. On the new machine:

   ```bash
   install -d -m 700 ~/.config/sops/age && age-keygen -o ~/.config/sops/age/keys.txt
   ```

   It prints the public key. On a Mac, SOPS looks in `~/Library/Application Support/sops/age/keys.txt` unless `SOPS_AGE_KEY_FILE` says otherwise.
2. Add the public key to `.sops.yaml` in each repository it must open, with the machine's name as a comment.
3. On a machine that can already open the files, lock them again for the new list:

   ```bash
   for f in $(git ls-files '*secrets.enc.env'); do sops updatekeys --yes "$f"; done
   ```

4. Commit, push. On the new machine: `git pull`, and decrypt one file to check.

## Remove a machine

1. Delete its line from `.sops.yaml`, run the loop of step 3 above, commit.
2. **The old versions stay in git, and its key still opens them.** If the machine was lost, stolen or doubtful, change the secrets themselves too, at the service that issued them. If it was wiped properly, step 1 is enough.

## Create the recovery key

Once. Nothing is written to a disk:

```bash
age-keygen
```

Copy the whole output into a Bitwarden secure note, "age recovery key, all homelab repositories". Add its public key to `.sops.yaml` in hanok, Plouf and family-media, and run the loop. Test it once:

```bash
read -rs SOPS_AGE_KEY && export SOPS_AGE_KEY    # paste the AGE-SECRET-KEY-… line
SOPS_AGE_KEY_FILE=/dev/null sops --decrypt stacks/ntfy/secrets.enc.env >/dev/null && echo ok; unset SOPS_AGE_KEY
```

## The move to tteokbokki

1. The new `docker-host` creates its own key (`hosts/tteokbokki/README.md`). Add it next to the old one: both machines can deploy during the move.
2. A week after the move, remove the old `docker-host` key. It was on a machine I own and wipe, so the secrets do not have to change for that reason.
3. A new Mac, or the same one after a reset, counts as a new machine: a new key in, the old one out.
