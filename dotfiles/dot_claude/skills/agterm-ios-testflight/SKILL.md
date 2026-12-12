---
name: agterm-ios-testflight
description: Update Pavel's own build of the agterm iPhone app and push it to his TestFlight ("agterm PK"). Use when asked to update, rebuild or ship the agterm iPhone or mobile app, to put a new agterm release on the phone, or when the phone app is older than the Mac agterm. Not for the Mac app (it updates itself), agterm-server, or pairing the phone with a host (the agterm skill).
---

# agterm iPhone app on our TestFlight

The upstream iPhone app (umputun/agterm, `ios/`) waits on Apple's review, so Pavel runs his own build under his team. It goes to TestFlight internal testing, which needs no review.

- Checkout: `~/Projects/agterm`, branch `pk/testflight`. Its one patch over upstream: the bundle id `com.karpovich.agterm.iphone` in `ios/project.yml`, plus `scripts/pk-testflight.sh`.
- App Store Connect: app "agterm PK", internal group "Me" with automatic distribution, so an uploaded build reaches the phone by itself once Apple finishes processing it.
- Push alerts do not work in this build, by design. The relay at push.agterm.com accepts only the upstream app id through App Attest. Do not try to fix it.

## Update

```sh
cd ~/Projects/agterm
git fetch --tags origin
tag=$(git describe --tags --abbrev=0 origin/master)   # the newest release
git rebase "$tag"
./scripts/pk-testflight.sh
```

Build from the release tag, not from master: the phone should match the agterm the Macs run (`agtermctl version`). The script takes the version from the tag and a time-based build number, so every run uploads a new build.

A rebase conflict can only be the bundle id line in `ios/project.yml`: keep `com.karpovich.agterm.iphone` and take everything else from upstream.

## When it fails

- `Copy failed` in export: Homebrew's `rsync` got onto PATH. The script already runs the export with the system PATH; keep that.
- Signing or `No Accounts` errors: Xcode on this Mac must be signed in to Pavel's Apple account (Xcode, Settings, Accounts). Ask him to sign in, never handle the password.
- A new upstream dependency or build step: read `scripts/test-ios.sh` and `scripts/setup-ios.sh` upstream, which the script follows.

To see the build state, open the app's TestFlight page in Pavel's browser through the `gidoractl` skill: `https://appstoreconnect.apple.com/apps/6846544306/testflight/ios`.
