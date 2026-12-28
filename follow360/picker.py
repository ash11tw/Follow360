"""Select an object on a local 360 preview. Tk is optional outside the Mac picker."""

import base64

import cv2

from .subject import prepare_subject, selection_frame, selection_pixels


def select_box(source, stabilize):
    try:
        import tkinter as tk
        from tkinter import ttk
    except ImportError as exc:
        raise RuntimeError(
            "Install Tk for your Python (Homebrew python-tk@3.12) or use the track command."
        ) from exc
    if source.frames < 2:
        raise ValueError("Choose a video with at least two frames")
    source, rotations = prepare_subject(source, stabilize)
    root = tk.Tk()
    root.title("Follow360  ·  Select a subject")
    root.resizable(False, False)
    root.configure(bg="#111b25")
    width = min(
        1280, root.winfo_screenwidth() - 100, 2 * (root.winfo_screenheight() - 330)
    )
    width = max(540, width // 2 * 2)
    height = width // 2
    duration = float(source.frames / source.fps)
    frame = tk.IntVar(value=0)
    status = tk.StringVar()
    time_text = tk.StringVar()
    end_text = tk.StringVar(value="")
    shifted = tk.BooleanVar(value=False)
    checks = tk.BooleanVar(value=True)
    distant = tk.BooleanVar(value=False)
    search = tk.StringVar(value="0")
    minimum = tk.StringVar(value="0")
    state = {}
    result = []
    tk.Label(
        root,
        text="Drag a box around one person or object",
        bg="#111b25",
        fg="white",
        font=("Helvetica", 18, "bold"),
        anchor="w",
    ).pack(fill="x", padx=18, pady=12)
    canvas = tk.Canvas(
        root,
        width=width,
        height=height,
        highlightthickness=0,
        cursor="crosshair",
        bg="black",
    )
    canvas.pack()

    def load(*_):
        state.clear()
        canvas.delete("all")
        start = float(frame.get() / source.fps)
        time_text.set(f"Start  {start:.2f} s")
        try:
            pano = selection_frame(source, start, rotations, shifted.get())
            small = cv2.resize(pano, (width, height), interpolation=cv2.INTER_AREA)
            png = cv2.imencode(".png", small)[1]
            state["image"] = tk.PhotoImage(data=base64.b64encode(png))
            canvas.create_image(0, 0, anchor="nw", image=state["image"])
            state["start"] = start
            status.set(
                "Pick a clear, distinctive area. Tracking runs forward from this frame."
            )
        except (ValueError, OSError) as error:
            status.set(str(error))

    def begin(event):
        if "image" in state:
            canvas.delete("selection")
            state.pop("box", None)
            state["origin"] = (event.x, event.y)

    def drag(event):
        if "origin" not in state:
            return
        x, y = state["origin"]
        x1, x2 = sorted((x, max(0, min(event.x, width))))
        y1, y2 = sorted((y, max(0, min(event.y, height))))
        canvas.delete("selection")
        for color, thickness in (("#101b25", 4), ("#49efba", 2)):
            canvas.create_rectangle(
                x1, y1, x2, y2, outline=color, width=thickness, tags="selection"
            )
        state["box"] = [x1 / width, y1 / height, (x2 - x1) / width, (y2 - y1) / height]
        status.set(
            "Drag again to change the selection. Leave End blank to follow until the clip ends or the subject is lost."
        )

    def accept():
        try:
            if "box" not in state:
                raise ValueError("Draw a box on the preview first.")
            seconds = float(search.get())
            if not 0 <= seconds <= 30:
                raise ValueError("Search after loss must be 0–30 seconds.")
            selection_pixels(state["box"], distant=distant.get() or seconds > 0)
            min_fov = float(minimum.get())
            if not 0 <= min_fov <= 120:
                raise ValueError("Minimum horizontal view must be 0–120 degrees.")
            end = float(end_text.get()) if end_text.get().strip() else duration
            if (
                not state["start"] < end <= duration
                or round(end * float(source.fps)) - frame.get() < 2
            ):
                raise ValueError(
                    "Choose a later end time within the video, or leave End blank."
                )
        except ValueError as error:
            status.set(str(error))
            return
        result.append(
            {
                "box": state["box"],
                "start": state["start"],
                "end": end,
                "shift_seam": shifted.get(),
                "min_fov": min_fov,
                "check_sheet": checks.get(),
                "distant": distant.get(),
                "reacquire": seconds,
            }
        )
        root.destroy()

    canvas.bind("<ButtonPress-1>", begin)
    canvas.bind("<B1-Motion>", drag)
    canvas.bind("<ButtonRelease-1>", drag)
    options = ttk.Frame(root)
    options.pack(fill="x")
    ttk.Checkbutton(
        options, text="Move seam to center", variable=shifted, command=load
    ).pack(side="left", padx=8, pady=5)
    ttk.Checkbutton(options, text="Save check JPG", variable=checks).pack(
        side="left", padx=8
    )
    ttk.Checkbutton(options, text="Distant (slower)", variable=distant).pack(
        side="left", padx=4
    )
    ttk.Label(options, text="Min view ° (0 = auto)").pack(side="left", padx=4)
    ttk.Entry(options, textvariable=minimum, width=4).pack(side="left", padx=4)
    recovery = ttk.Frame(root)
    recovery.pack(fill="x")
    ttk.Label(recovery, text="Search after loss (s)").pack(side="left", padx=8)
    ttk.Entry(recovery, textvariable=search, width=4).pack(side="left")
    ttk.Label(
        recovery, text="0 = off. Up to 30 s enables Distant. Review any gaps."
    ).pack(side="left", padx=6)
    bar = tk.Frame(root, bg="#111b25")
    bar.pack(fill="x", padx=16, pady=(10, 0))

    def label(**kwargs):
        tk.Label(bar, bg="#111b25", fg="#f2f5f9", **kwargs).pack(side="left", padx=5)

    label(textvariable=time_text, width=15)
    slider = tk.Scale(
        bar,
        variable=frame,
        from_=0,
        to=source.frames - 2,
        orient="horizontal",
        showvalue=False,
        highlightthickness=0,
        bg="#111b25",
        troughcolor="#43515e",
    )
    slider.pack(side="left", expand=True, fill="x", padx=8)
    slider.bind("<ButtonRelease-1>", load)
    slider.bind("<KeyRelease>", load)
    label(text=f"End (s)  /  {duration:.2f}")
    ttk.Entry(bar, textvariable=end_text, width=9).pack(side="left", padx=6)
    ttk.Button(bar, text="Cancel", command=root.destroy).pack(side="left", padx=4)
    ttk.Button(bar, text="Use selection", command=accept).pack(side="left", padx=4)
    tk.Label(
        root,
        textvariable=status,
        anchor="w",
        fg="#9de8da",
        bg="#111b25",
        wraplength=width - 36,
    ).pack(fill="x", padx=18, pady=12)
    root.bind("<Escape>", lambda _: root.destroy())
    root.bind("<Return>", lambda _: accept())
    load()
    root.lift()
    root.mainloop()
    if not result:
        raise SystemExit()
    return result[0]
