# Publish a GitHub release

Copy the tested EXE from `Source/Logger/dist` to `Windows/Infineon_Magnetic_Logger_2.exe` and commit it with the corresponding source. Use that same file for the release download and check that the source ZIP contains the matching executable.

Build the Windows executable and the firmware using the [build guide](BUILD.md). Run the logger tests and verify the HEX images match the intended board models. Give any new firmware build its own versioned filename.

Push the tested source and build instructions to `main`. On GitHub, open **Releases → Draft a new release**. Choose a new version tag targeting the tested commit, then attach the Windows executable, both measurement firmware images, and a SHA-256 checksum list. Give the release a title and note which HEX goes with each board. GitHub generates the source archives from the tag. [GitHub release instructions](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)

To connect GitHub CLI for future uploads, run `gh auth login --hostname github.com --git-protocol https --web` in PowerShell and approve the sign-in in your browser. Run `gh auth status` to confirm the connection. [GitHub CLI sign-in instructions](https://cli.github.com/manual/gh_auth_login)
