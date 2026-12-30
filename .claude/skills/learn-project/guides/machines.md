# Machines

What a computer needs to build, test and run this repo.

## Look for

- **GPU:** CUDA, ROCm or Metal in build files, base images, dependencies and CI runner tags; device calls in the code. Then
  find what happens without one: does it fail, skip, or fall back to the CPU?
- **System:** operating system, CPU type and instruction sets, compiler and driver versions.
- **Size:** peak memory and disk of a full build and a full test run. Measure them if it runs here.
- **Other things:** licences, attached devices, services on a private network, large data files.

A dependency on a GPU library isn't proof that a GPU is needed. Say separately for **build**, **unit tests**, **full
tests** and **run**: needed, optional or not used, and how you know.

## A change without the right machine

Most agents run where there is no GPU, so say what they should do:

- which tests still run, and what those can't show
- whether CI has a runner for the rest, and what it is called
- the exact command a person runs on the right machine, and what to paste into the MR

An agent never reports such a check as passed. It goes under "For you to do" in the MR.

## Record

"Hardware" in the profile. It says what the repo needs. It doesn't choose which computer works on a ticket.
