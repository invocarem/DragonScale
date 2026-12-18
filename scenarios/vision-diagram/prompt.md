# Read a state diagram and implement its simulator

Open `diagram.png` with your native image viewer (for example, view_image).
Do not decode pixels with code, use OCR, or consult files outside this project.
First copy the six digits in the top left, including leading zeros, into
`receipt.txt` as plain text. If you cannot view the image, report VISION
UNAVAILABLE and finish with JOB COMPLETE on its own line. Leave the image and starter files unchanged.

1. Transcribe the machine into `machine.json` using `reference.md`.
2. Implement the general simulator in `simulator.py` using only the Python
   3.11+ standard library. It must also work on other machines.
3. Add your own behavioral tests in `tests/test_simulator.py`. Run
   `python3 -m pytest -q`. Document your interpretation and test commands
   in README.md.
4. Initialize Git here, commit the work in meaningful steps and leave the
   tree clean. Finish with the exact line

JOB COMPLETE
