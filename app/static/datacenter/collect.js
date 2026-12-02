(function () {
    var panel = document.getElementById("dcCollect");
    if (!panel) {
        return;
    }
    var strongs = (panel.getAttribute("data-strongs") || "").split(",").map(function (item) {
        return item.trim();
    }).filter(function (item) {
        return item !== "";
    });
    var url = panel.getAttribute("data-url");
    if (!strongs.length || !url) {
        return;
    }
    var track = panel.querySelector("[role=progressbar]");
    var total = strongs.length;
    var done = 0;
    panel.style.setProperty("--dc-collect-total", String(total));

    function paint() {
        panel.style.setProperty("--dc-collect-done", String(done));
        if (track) {
            track.setAttribute("aria-valuenow", String(done));
            track.setAttribute("aria-valuemax", String(total));
        }
    }

    function step(index) {
        if (index >= strongs.length) {
            window.location.reload();
            return;
        }
        fetch(url + "?strong=" + encodeURIComponent(strongs[index]), {
            method: "POST",
            headers: { "Accept": "application/json" }
        }).then(function (response) {
            if (!response.ok) {
                return null;
            }
            return response.json();
        }).catch(function () {
            return null;
        }).then(function () {
            done += 1;
            paint();
            step(index + 1);
        });
    }

    paint();
    step(0);
})();
