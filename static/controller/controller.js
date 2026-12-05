import {

    getCurrentSlide,

    nextItem,

    previousItem,

    selectSlide,

    showHolding,

    hideHolding,

    getSequence


}
    from "/static/common/api.js";


let currentSlideIndex = -1;

async function refreshController() {

    let slide;

    try {

        slide =
            await getCurrentSlide();

        if (!slide || !Array.isArray(slide.slides)) {

            throw new Error(
                "Invalid slide response from server"
            );

        }

    }

    catch (error) {

        console.error("Failed to load current slide:", error);

        return;

    }

    document
        .getElementById("title")
        .textContent =
        slide.title;

    const panel =
        document.getElementById("slideButtons");

    const currentSlideCount =
        panel.childElementCount;

    const buttonsNeedRebuild =
        currentSlideCount !== slide.slides.length ||
        panel.dataset.title !== slide.title;

    panel.dataset.title =
        slide.title;

    if (buttonsNeedRebuild) {

        panel.innerHTML = "";

        /*
         * Put Dp. and Ch. paragraphs first.
         *
         * All other paragraphs remain in their
         * original order.
         */
        const topSlides =
            slide.slides.filter(
                item => isTopSlide(item)
            );

        const otherSlides =
            slide.slides.filter(
                item => !isTopSlide(item)
            );

        const orderedSlides = [
            ...topSlides,
            ...otherSlides
        ];

        orderedSlides.forEach(item => {

            /*
             * Find the original slide index.
             *
             * The Presenter still expects the
             * original slide index.
             */
            const index =
                slide.slides.indexOf(item);

            const button =
                document.createElement("button");

            /*
             * Use the first few words of the
             * lyrics as the button label.
             */
            button.textContent =
                slideButtonLabel(item);

            /*
             * Remember the original slide index.
             */
            button.dataset.index =
                index;

            /*
             * Determine which paragraph this
             * button belongs to.
             *
             * For example:
             *
             * 1a, 1b, 1c -> group 1
             * 2a, 2b     -> group 2
             * 3          -> group 3
             */
            button.dataset.group =
                getSlideGroup(item);

            button.onclick =
                async () => {

                    console.log(
                        `Button clicked for slide index: ${index}`
                    );

                    await selectSlide(index);

                    await refreshController();

                };

            panel.appendChild(button);

        });

    }

    /*
     * Highlight the currently selected slide.
     *
     * We use the stored original slide index
     * because the buttons may have been reordered.
     */
    [...panel.children].forEach(button => {

        const buttonIndex =
            Number(button.dataset.index);

        button.classList.toggle(
            "selected",
            buttonIndex === slide.currentSlideIndex
        );

    });

    currentSlideIndex =
        slide.currentSlideIndex;
    await refreshSequence();


async function refreshSequence() {

    let sequence;

    try {

        sequence = await getSequence();

    }

    catch (error) {

        console.error("Failed to load sequence:", error);

        return;

    }

    const panel =

        document.getElementById("sequenceList");

    const currentItemIndex =

        sequence.currentItemIndex;

    panel.innerHTML = "";

    sequence.items.forEach((item, index) => {

        const listItem =

            document.createElement("li");

        listItem.textContent =

            sequenceItemLabel(index, item);

        listItem.dataset.index = index;

        listItem.classList.toggle(

            "selected",

            index === currentItemIndex

        );

        panel.appendChild(listItem);

    });

}

/*

 * Build a display label for a sequence item.

 * Hymns are identified by their file name,

 * responses by their title.

 */

function sequenceItemLabel(index, item) {

    let label = "";

    if (item.title) {

        label = item.title;

    }

    else if (item.file) {

        label = item.file

            .replace(/\.md$/, "")

            .replace(/_/g, " ")

            .split(" ")

            .map(part =>

                part.charAt(0).toUpperCase() +

                part.slice(1)

            )

            .join(" ");

    }

    else {

        label = item.type;

    }

    return `${index + 1}. ${label}`;

}


}

document
    .getElementById("nextItem")
    .onclick =
    async () => {

        try {

            const slide =
                await getCurrentSlide();

            if (slide.holding) {

                // Second press:
                // The holding screen for the next hymn is being
                // displayed, so reveal its first slide of lyrics.
                await hideHolding();

            }
            else {

                // First press:
                // Advance to the next hymn and show the holding
                // screen. The controller displays the next hymn's
                // title and lyrics buttons while the client shows
                // the holding image.
                await nextItem();

                await showHolding();

            }

            await refreshController();

        }

        catch (error) {

            console.error("Failed to advance to next hymn:", error);

        }

    };


document
    .getElementById("previousItem")
    .onclick =
    async () => {

        await previousItem();

        await refreshController();

    };

document
    .getElementById("downloadPackage")
    .addEventListener(
        "click",
        downloadPackage
    );


refreshController();

const events =
    new EventSource("/api/events");

events.onmessage =
    async () => {

        await refreshController();

    };



/*

 * Keep the bottom pane of the right pane at a

 * 16:9 width-to-height ratio by deriving its

 * height from its width.

 */

const clientPane =

    document.getElementById("clientPane");

function resizeClientPane() {

    clientPane.style.height =

        Math.floor(

            clientPane.clientWidth * 9 / 16

        ) + "px";

}

window.addEventListener("load", resizeClientPane);

window.addEventListener("resize", resizeClientPane);

resizeClientPane();


const MONTHS = [

    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"

];

/*
 * Pad a number to two digits with a leading zero.
 */
function pad2(value) {

    return String(value).padStart(2, "0");

}

/*
 * Format a Mass date and time as DD MMM YY HH:mm.
 *
 * The date and time come from the downloaded package. If they are
 * not available, fall back to the date and time embedded in the
 * package file name (seqYYYY-MM-DD_HHHH.json).
 */
function formatPackageDateTime(massDate, massTime, packageName) {

    let dateTime = null;

    if (massDate && massTime) {

        dateTime = new Date(`${massDate}T${massTime}`);

    }
    else if (packageName) {

        const match =
            packageName.match(
                /^seq(\d{4}-\d{2}-\d{2})_(\d{2})(\d{2})\.json$/
            );

        if (match) {

            dateTime = new Date(
                `${match[1]}T${match[2]}:${match[3]}`
            );

        }

    }

    if (!dateTime || Number.isNaN(dateTime.getTime())) {

        return "";

    }

    return (
        pad2(dateTime.getDate()) + " " +
        MONTHS[dateTime.getMonth()] + " " +
        String(dateTime.getFullYear()).slice(-2) + " " +
        pad2(dateTime.getHours()) + ":" +
        pad2(dateTime.getMinutes())
    );

}

async function downloadPackage() {

    const button =
        document.getElementById(
            "downloadPackage"
        );


    button.disabled = true;

    const originalText =
        button.textContent;

    button.textContent =
        "Downloading...";

    try {

        const response =
            await fetch(
                "/api/download",
                {
                    method: "POST"
                }
            );

        const responseText =
            await response.text();

        let data = {};

        try {

            data = JSON.parse(responseText);

        }
        catch {

            throw new Error(
                `Download failed: HTTP ${response.status} ` +
                `(${response.statusText})`
            );

        }

        if (!response.ok) {

            throw new Error(
                data.detail ||
                "Unable to download package."
            );

        }

        const packageDateTime =
            formatPackageDateTime(
                data.massDate,
                data.massTime,
                data.package
            );

        document
            .getElementById("packageDateTime")
            .textContent = packageDateTime;

        alert(
            `Downloaded ${data.package}`
        );

        

    }

    catch (error) {

        console.error(
            "Package download failed:",
            error
        );

        alert(
            error.message
        );

    }

    finally {

        button.disabled = false;

        button.textContent =
            originalText;

    }

}


function slideButtonLabel(slide) {

    const text = (slide.text || "")
        .replace(/\s+/g, " ")
        .trim();

    if (!text) {
        return slide.label;
    }

    const words = text.split(" ");

    const maxWords = 18;

    if (words.length <= maxWords) {
        return words.join(" ");
    }

    return words
        .slice(0, maxWords)
        .join(" ") + "…";
}

function getSlideGroup(slide) {

    const label =
        (slide.label || "").trim();

    /*
     * Dp. and Ch. paragraphs have their own
     * special colour group.
     */
    if (isTopSlide(slide)) {
        return "top";
    }

    /*
     * Split slides such as:
     *
     * 1a
     * 1b
     * 1c
     *
     * all belong to paragraph 1.
     */
    const match =
        label.match(/^(\d+)/);

    if (match) {
        return match[1];
    }

    /*
     * Fallback for an unexpected label.
     */
    return "other";

}

function isTopSlide(slide) {

    const text =
        (slide.text || "").trim();

    return (
        /^Dp\./i.test(text) ||
        /^Ch\./i.test(text)
    );

}