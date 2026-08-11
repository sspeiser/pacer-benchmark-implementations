"use strict";

const participantSelect = document.getElementById("participant-id");
const testSelect = document.getElementById("add-test-id");

if (participantSelect && testSelect) {
    participantSelect.addEventListener("change", () => {
        const participant = participantSelect.selectedOptions[0];
        testSelect.value = participant?.dataset.nextTestId || "";
    });
}
