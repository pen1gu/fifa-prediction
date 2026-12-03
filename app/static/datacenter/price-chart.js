(function () {
    var dataEl = document.getElementById("priceJson");
    var canvas = document.getElementById("priceChart");
    var minEl = document.getElementById("priceMin");
    var maxEl = document.getElementById("priceMax");
    if (!dataEl || !canvas || !canvas.getContext) {
        return;
    }
    var points = JSON.parse(dataEl.textContent);
    var ctx = canvas.getContext("2d");
    var line = getComputedStyle(document.documentElement).getPropertyValue("--dc-chart").trim() || "#3182f6";
    var days = 365;
    var hover = -1;
    var coords = [];

    function formatBp(value) {
        return String(value).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    }

    function trace(path) {
        if (!coords.length) {
            return;
        }
        path.moveTo(coords[0].x, coords[0].y);
        for (var i = 0; i < coords.length - 1; i++) {
            var p0 = coords[i - 1] || coords[i];
            var p1 = coords[i];
            var p2 = coords[i + 1];
            var p3 = coords[i + 2] || p2;
            path.bezierCurveTo(
                p1.x + (p2.x - p0.x) / 6,
                p1.y + (p2.y - p0.y) / 6,
                p2.x - (p3.x - p1.x) / 6,
                p2.y - (p3.y - p1.y) / 6,
                p2.x,
                p2.y
            );
        }
    }

    function dot(x, y) {
        ctx.beginPath();
        ctx.arc(x, y, 4.5, 0, Math.PI * 2);
        ctx.fillStyle = "#ffffff";
        ctx.fill();
        ctx.lineWidth = 2.5;
        ctx.strokeStyle = line;
        ctx.stroke();
    }

    function draw() {
        var visible = points.slice(Math.max(0, points.length - days));
        var values = visible.map(function (point) { return point.value; });
        var low = Math.min.apply(null, values);
        var high = Math.max.apply(null, values);
        minEl.textContent = formatBp(low);
        maxEl.textContent = formatBp(high);
        var dpr = window.devicePixelRatio || 1;
        var width = canvas.clientWidth || 720;
        var height = 228;
        canvas.style.height = height + "px";
        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, width, height);
        var padLeft = 8;
        var padRight = 8;
        var padTop = 28;
        var padBottom = 28;
        var span = (high - low) || 1;
        var head = span * 0.12;
        function xAt(index) {
            if (visible.length === 1) {
                return width / 2;
            }
            return padLeft + (width - padLeft - padRight) * index / (visible.length - 1);
        }
        function yAt(value) {
            return padTop + (height - padTop - padBottom) * (high + head - value) / (span + head * 2);
        }
        coords = visible.map(function (point, index) {
            return { x: xAt(index), y: yAt(point.value), point: point };
        });
        var floor = height - padBottom;
        ctx.beginPath();
        trace(ctx);
        ctx.lineTo(coords[coords.length - 1].x, floor);
        ctx.lineTo(coords[0].x, floor);
        ctx.closePath();
        var fade = ctx.createLinearGradient(0, padTop, 0, floor);
        fade.addColorStop(0, "rgba(49, 130, 246, 0.28)");
        fade.addColorStop(1, "rgba(49, 130, 246, 0)");
        ctx.fillStyle = fade;
        ctx.fill();
        ctx.beginPath();
        trace(ctx);
        ctx.strokeStyle = line;
        ctx.lineWidth = 2.5;
        ctx.lineJoin = "round";
        ctx.lineCap = "round";
        ctx.stroke();
        var focus = hover >= 0 ? coords[hover] : coords[coords.length - 1];
        if (hover >= 0) {
            ctx.beginPath();
            ctx.moveTo(focus.x, padTop - 8);
            ctx.lineTo(focus.x, floor);
            ctx.strokeStyle = "rgba(49, 130, 246, 0.35)";
            ctx.lineWidth = 1;
            ctx.stroke();
        }
        dot(coords[coords.length - 1].x, coords[coords.length - 1].y);
        if (hover >= 0) {
            dot(focus.x, focus.y);
            var label = formatBp(focus.point.value);
            ctx.font = "600 12px sans-serif";
            var box = ctx.measureText(label).width + 16;
            var boxX = Math.min(Math.max(focus.x - box / 2, 0), width - box);
            var boxY = Math.max(focus.y - 34, 0);
            ctx.beginPath();
            ctx.moveTo(boxX + 6, boxY);
            ctx.arcTo(boxX + box, boxY, boxX + box, boxY + 22, 6);
            ctx.arcTo(boxX + box, boxY + 22, boxX, boxY + 22, 6);
            ctx.arcTo(boxX, boxY + 22, boxX, boxY, 6);
            ctx.arcTo(boxX, boxY, boxX + box, boxY, 6);
            ctx.closePath();
            ctx.fillStyle = "#ffffff";
            ctx.shadowColor = "rgba(0, 27, 55, 0.12)";
            ctx.shadowBlur = 8;
            ctx.shadowOffsetY = 2;
            ctx.fill();
            ctx.shadowColor = "transparent";
            ctx.fillStyle = "#191f28";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(label, boxX + box / 2, boxY + 11);
        }
        ctx.shadowColor = "transparent";
        ctx.fillStyle = "#8b95a1";
        ctx.font = "12px sans-serif";
        ctx.textBaseline = "alphabetic";
        ctx.textAlign = "left";
        ctx.fillText(visible[0].label || "", xAt(0), height - 8);
        ctx.textAlign = "right";
        ctx.fillText(visible[visible.length - 1].label || "", xAt(visible.length - 1), height - 8);
    }

    canvas.addEventListener("mousemove", function (event) {
        var rect = canvas.getBoundingClientRect();
        var x = event.clientX - rect.left;
        var nearest = 0;
        var best = Infinity;
        coords.forEach(function (item, index) {
            var gap = Math.abs(item.x - x);
            if (gap < best) {
                best = gap;
                nearest = index;
            }
        });
        if (nearest !== hover) {
            hover = nearest;
            draw();
        }
    });
    canvas.addEventListener("mouseleave", function () {
        hover = -1;
        draw();
    });
    document.querySelectorAll("#priceRanges button").forEach(function (button) {
        button.addEventListener("click", function () {
            document.querySelectorAll("#priceRanges button").forEach(function (other) {
                other.classList.remove("is-active");
            });
            button.classList.add("is-active");
            days = Number(button.getAttribute("data-days"));
            hover = -1;
            draw();
        });
    });
    draw();
})();
