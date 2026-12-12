"""Язык интерфейса: русский (исходные тексты) и английский.

T(текст) возвращает перевод, если выбран английский и перевод известен; иначе исходный текст.
retranslate(root) переводит все виджеты окна (исходный русский текст хранится в свойствах виджетов)."""
from __future__ import annotations

from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QComboBox, QGroupBox, QLabel, QMenu, QTableWidget,
                               QToolButton, QWidget)

LANG = "ru"

EN = {
    # боковая панель
    "ФАЙЛЫ": "FILES", "ПРОЕКТ": "PROJECT", "РАСКЛАДКА": "NESTING", "СОХРАНИТЬ": "EXPORT", "ПРОСМОТР": "VIEW",
    "ХОЛСТ": "CANVAS", "ПРАВКА (Пробел — поворот)": "EDIT (Space — rotate)", "ВНЕШНИЙ ВИД": "APPEARANCE",
    "Добавить файлы": "Add files", "Добавить папку": "Add folder", "Очистить список": "Clear list",
    "Открыть проект": "Open project", "Сохранить проект": "Save project", "Сохранить как…": "Save as…",
    "▶ Запустить раскладку": "▶ Run nesting", "Остановить": "Stop", "Сохранить DXF": "Save DXF",
    "Сохранить SVG": "Save SVG", "Детали": "Parts", "Раскладка": "Layout", "Показать всё": "Fit view",
    "Номера": "Numbers", "Повернуть на 90°": "Rotate 90°", "Отменить правку": "Undo edit",
    "Тема": "Theme", "Тема: авто": "Theme: auto", "Тема: тёмная": "Theme: dark", "Тема: светлая": "Theme: light",
    "Тон: прожарка": "Tone: roast", "Тон: деловой": "Tone: business", "Язык": "Language",
    # тон «прожарка» и деловой
    "Захреначь ещё!": "Hit me with more!", "Захреначь папку!": "Throw in a folder!", "Выкинь файл": "Toss the file",
    "Выкинь позицию": "Toss the item", "Всё под нож!": "Everything goes!", "Все в бой": "All in",
    "Все по домам": "All go home", "▶  ХРЕНАЧЬ РАСКЛАДКУ!": "▶  NEST THIS THING!", "▶ Хреначь раскладку!": "▶ Nest it!",
    "Хреначу…": "Crunching…", "Хватит!": "Enough!", "Слить в DXF": "Dump to DXF", "Слить в SVG": "Dump to SVG",
    "Что будем кромсать": "What we'll be slicing", "Жертвы раскроя": "Cutting victims",
    "Удалить файл": "Remove file", "Удалить позицию": "Remove item", "Все вкл.": "All on", "Все выкл.": "All off",
    "▶  ЗАПУСТИТЬ РАСКЛАДКУ": "▶  RUN NESTING", "Идёт расчёт…": "Calculating…", "Стоп": "Stop",
    "Файлы": "Files", "Позиции деталей": "Parts list",
    "<b>Файлы</b>": "<b>Files</b>", "<b>Позиции деталей</b>": "<b>Parts list</b>",
    "<b>Что будем кромсать</b>": "<b>What we'll be slicing</b>", "<b>Жертвы раскроя</b>": "<b>Cutting victims</b>",
    "<b>Отчёт</b>": "<b>Report</b>",
    "⇩  Перетащите сюда файлы DXF/SVG или целую папку из Проводника": "⇩  Drop DXF/SVG files or a whole folder here",
    "⇩  Бросай сюда DXF/SVG или целую папку — не стесняйся": "⇩  Drop DXF/SVG files or a folder here — don't be shy",
    "Добавьте файлы DXF/SVG или папку с ними (можно перетащить в окно)": "Add DXF/SVG files or a folder (you can drag them into the window)",
    "Кидай файлы DXF/SVG или папку — прямо в окно, не стесняйся": "Throw DXF/SVG files or a folder right into the window",
    "Раскладка…": "Nesting…", "Раскладка готова": "Nesting done", "Готово. Больше в лист не влезет.": "Done. Not a millimeter more fits.",
    "Хреначу раскладку…": "Nesting…", "Сохранено:": "Saved:", "Готово, унесло:": "Done, dumped to:",
    "Нет деталей для раскладки: добавьте файлы и проверьте галочки и количество.": "No parts to nest: add files and check the ticks and quantities.",
    "Нечего хреначить: добавь файлы и проверь галочки и количество.": "Nothing to nest: add files and check the ticks and quantities.",
    "Сначала выполните раскладку.": "Run the nesting first.", "Сначала нахреначь раскладку, потом сливай.": "Nest first, dump later.",
    "Выберите файл в списке «Файлы».": "Select a file in the Files list.", "Выберите позицию в таблице.": "Select a row in the table.",
    "Сначала ткни в файл в списке.": "Pick a file in the list first.", "Сначала ткни в позицию в таблице.": "Pick a row in the table first.",
    # таблица
    "№": "No.", "Название / файл": "Name / file", "Кол-во": "Qty", "Ширина": "Width", "Высота": "Height",
    "Площадь, мм²": "Area, mm²", "Вращение": "Rotation", "Текстура": "Grain",
    "Нет": "None", "0°/180°": "0°/180°", "Кратно 90°": "Multiples of 90°", "Свободно": "Free", "Размер, мм": "Size, mm", "Текст.": "Grain",
    "Нет — не вращать; 0°/180° — только переворот; Кратно 90° — повороты на 90°; Свободно — угол подбирает программа": "None — no rotation; 0°/180° — flip only; Multiples of 90° — 90° turns; Free — angle chosen automatically",
    "Включить позицию в раскладку": "Include this item in the nesting",
    # правая панель
    "Лист материала": "Sheet", "Длина листа (X)": "Sheet length (X)", "Ширина листа (Y)": "Sheet width (Y)",
    "Направление текстуры": "Grain direction", "Горизонтально (вдоль длины)": "Horizontal (along length)",
    "Вертикально (вдоль ширины)": "Vertical (along width)", "Количество листов": "Number of sheets",
    "сколько потребуется": "as many as needed", "Отступ от края": "Edge margin",
    "Расстояние между деталями": "Gap between parts", "Диаметр фрезы": "Tool diameter",
    "Текстура и алгоритм": "Grain and algorithm", "Сохранять направление текстуры": "Keep grain direction",
    "Свободное вращение (угол подбирает программа)": "Free rotation (angle chosen automatically)",
    "Точность поиска": "Search accuracy", "Быстро (6 мм)": "Fast (6 mm)", "Нормально (4 мм)": "Normal (4 mm)",
    "Точно (2,5 мм)": "Precise (2.5 mm)", "Упрощение при сохранении": "Simplify on export", "без упрощения": "no simplification",
    "Вариантов раскладки": "Layout variants", "Процессов расчёта": "Worker processes", "все ядра": "all cores",
    "Параметры импорта": "Import settings", "Гравировка: сохранять рисунок внутри детали": "Engraving: keep drawings inside parts",
    "Допуск стыковки": "Join tolerance", "Точность кривых": "Curve accuracy", "Игнорировать внешнюю рамку": "Ignore outer frame",
    "Применить к файлам": "Apply to files", "Файлы не добавлены.": "No files added.",
    "Комплект": "Kit", "подобрать": "auto", "комплектов: ": "kits: ",
    "Вариант:": "Variant:", "Лист:": "Sheet:", "Шаг привязки:": "Snap step:", "выкл.": "off",
    "Отступ от края листа до деталей": "Distance from the sheet edge to parts",
    "Куда направлены волокна на листе. Волокна детали идут вдоль её нарисованной оси X\n(как в БАЗИС-Мебельщик), поэтому при «Вертикально» такие детали укладываются повёрнутыми на 90°.":
        "Grain direction on the sheet. A part's grain runs along its drawn X axis (as in BAZIS-Mebelshchik),\nso with «Vertical» such parts are laid rotated by 90°.",
    "Точки привязки на листе и шаг стрелок на клавиатуре. 0 — без привязки.": "Snap points on the sheet and the arrow-key step. 0 — no snapping.",
    # меню
    "Файл": "File", "Правка": "Edit", "Вид": "View", "Линии": "Guides", "Настройки": "Settings", "Справка": "Help",
    "Выход": "Exit", "Русский": "Русский", "English": "English", "О программе": "About",
    "Экспорт DXF…": "Export DXF…", "Экспорт SVG…": "Export SVG…", "Выделить всё": "Select all",
    "Снять выделение": "Deselect", "Вертикальная линия": "Vertical guide", "Горизонтальная линия": "Horizontal guide",
    "Удалить все линии": "Delete all guides", "│ Верт. линия": "│ V guide", "─ Гориз. линия": "─ H guide",
    "Вспомогательная линия": "Guide line", "Положение линии, мм:": "Line position, mm:",
    "Удалить линию": "Delete guide", "Изменить положение…": "Change position…",
    # меню холста
    "Повернуть": "Rotate", "На 90° против часовой": "90° counter-clockwise", "На 90° по часовой": "90° clockwise",
    "На 45° против часовой": "45° counter-clockwise", "На 45° по часовой": "45° clockwise", "На 180°": "180°",
    "На свой угол…": "Custom angle…", "Ось вращения": "Rotation axis",
    "Центр каждой детали (группы — общий центр)": "Center of each part (groups — common center)",
    "Центр выделенных деталей": "Center of selection", "Левый нижний угол выделения": "Bottom-left of selection",
    "Своя точка на листе…": "Custom point on the sheet…", "Отзеркалить": "Mirror", "По X (лево ↔ право)": "Along X (left ↔ right)",
    "По Y (верх ↔ низ)": "Along Y (top ↔ bottom)", "Переместить": "Move", "На расстояние по X и Y…": "By distance in X and Y…",
    "Стрелки — на шаг привязки (Shift — на 10 шагов)": "Arrows — one snap step (Shift — 10 steps)",
    "Копировать": "Copy", "Удалить": "Delete", "Сгруппировать": "Group", "Разгруппировать": "Ungroup",
    "Заблокировать вращение": "Lock rotation", "Заморозить на месте": "Freeze in place",
    "Перераскладить остальное вокруг замороженных": "Re-nest the rest around frozen parts",
    "Отменить правку": "Undo edit",
    "Выбрано деталей: ": "Selected parts: ", "Ничего не выбрано.": "Nothing selected.",
    "Правка отменена.": "Edit undone.", "Лимит листов (комплекты)": "Sheet limit (kits)", "Правка возвращена.": "Edit redone.", "Вернуть правку": "Redo edit",
    "Комплект: количество в таблице — деталей в одном комплекте. Задайте лимит листов; число комплектов программа подберёт по максимальному КИМ.": "Kit: table quantity = parts per ONE kit. Set the sheet limit; the program picks the number of kits for the best material utilisation.", "╱ Линия по линии": "╱ Guide from line", "│ Верт.": "│ Vert.", "─ Гориз.": "─ Horiz.",
    "Линия по линии (привязка)": "Guide from line (snap)", "Привязка": "Snap", "точка": "point",
    "Точка X, мм": "Point X, mm", "Точка Y, мм": "Point Y, mm", "Угол, градусов": "Angle, degrees",
    "угол": "corner", "узел": "node", "центр линии": "line midpoint", "центр детали": "part center",
    "центр отверстия": "hole center", "пересечение линий": "line intersection",
    "пересечение вспомогательных линий": "guide intersection", "сетка": "grid", "угол листа": "sheet corner",
    "Щёлкните по линии детали или листа — по ней берётся угол.": "Click a part or sheet line — its angle is used.",
    "Вспомогательная линия: наведите на линию детали и щёлкните. Привязки: угол, узел, центр линии, центр детали и отверстия, пересечения, сетка. Esc — отмена.":
        "Guide line: hover a part line and click. Snaps: corner, node, line midpoint, part and hole centers, intersections, grid. Esc — cancel.",
    "Создать вспомогательную линию по линии детали: щёлкните по любой линии — новая линия пройдёт под тем же углом через точку привязки (угол, узел, центр, пересечение, центр отверстия, сетка).":
        "Create a guide from a part line: click any line — the new guide runs at the same angle through the snap point (corner, node, center, intersection, hole center, grid).", " мм": " mm", "Линии изменены.": "Guides changed.",
    "Вспомогательные линии рисуются на листе: сначала выполните раскладку.": "Guide lines live on the sheet: run the nesting first.",
    "Раскладка деталей по реальным контурам.": "True-shape nesting of parts.",
    "Добавлено файлов: {n}": "Files added: {n}", "Захреначено файлов: {n}": "Files crunched: {n}",
    "Вспомогательная линия: появится на листе, её можно тянуть мышью.\nДвойной щелчок по линии — ввести положение числом, правая кнопка — удалить.\nДетали при перетаскивании прилипают к линиям краями.":
        "Guide line: appears on the sheet, drag it with the mouse.\nDouble-click a line to type its position, right-click to delete.\nParts snap to guides by their edges while dragging.",
}


def T(s: str) -> str:
    if LANG == "en" and s:
        if s in EN:
            return EN[s]
        if "\t" in s:
            a, b = s.split("\t", 1)
            return EN.get(a, a) + "\t" + b
    return s


def set_lang(lang: str):
    global LANG
    LANG = "en" if lang == "en" else "ru"


def _orig(obj, key: str, current: str) -> str:
    """Исходный (русский) текст виджета: запоминаем при первом обращении."""
    name = "_ru_" + key
    if name not in obj.__dict__:
        obj.__dict__[name] = current
    return obj.__dict__[name]


def retranslate(root: QWidget):
    for w in [root] + root.findChildren(QWidget):
        if isinstance(w, QToolButton) and w.defaultAction() is not None:
            continue                            # текст и подсказка идут от действия (QAction) — оно переводится ниже
        if w.__dict__.get("_noi18n"):          # текст задаёт сам код (тон, тема): уже переведён
            tip = w.toolTip()
            if tip or "_ru_tip" in w.__dict__:
                w.setToolTip(T(_orig(w, "tip", tip)))
            continue
        if isinstance(w, QLabel):
            w.setText(T(_orig(w, "t", w.text())))
        elif isinstance(w, QAbstractButton):
            w.setText(T(_orig(w, "t", w.text())))
        elif isinstance(w, QGroupBox):
            w.setTitle(T(_orig(w, "t", w.title())))
        elif isinstance(w, QAbstractSpinBox):
            if hasattr(w, "specialValueText"):
                w.setSpecialValueText(T(_orig(w, "s", w.specialValueText())))
            if hasattr(w, "prefix"):
                w.setPrefix(T(_orig(w, "p", w.prefix())))
            if hasattr(w, "suffix"):
                w.setSuffix(T(_orig(w, "x", w.suffix())))
        elif isinstance(w, QComboBox):
            items = _orig(w, "items", [w.itemText(i) for i in range(w.count())])
            if w.count() == len(items):
                for i, t in enumerate(items):
                    w.setItemText(i, T(t))
        elif isinstance(w, QTableWidget):
            labels = _orig(w, "hdr", [w.horizontalHeaderItem(i).text() if w.horizontalHeaderItem(i) else ""
                                      for i in range(w.columnCount())])
            w.setHorizontalHeaderLabels([T(t) for t in labels])
        tip = w.toolTip()
        if tip or "_ru_tip" in w.__dict__:
            w.setToolTip(T(_orig(w, "tip", tip)))
    for a in root.findChildren(QAction):
        if not a.__dict__.get("_noi18n"):
            a.setText(T(_orig(a, "t", a.text())))
        if a.toolTip() or "_ru_tip" in a.__dict__:
            a.setToolTip(T(_orig(a, "tip", a.toolTip())))
    for m in root.findChildren(QMenu):
        m.setTitle(T(_orig(m, "t", m.title())))


EN.update({
    "Материалы": "Materials", "Списки материалов…": "Material lists…", "Материал": "Material", "Материал:": "Material:",
    "Списки…": "Lists…", "Свободное вращение": "Free rotation", "Беречь направление текстуры": "Keep grain direction",
    "Гравировка внутри детали": "Engraving inside part",
    "поз.": "items", "шт.": "pcs", "Комплектов": "Kits", "Перенести в материал": "Move to material",
    "Развернуть все": "Expand all", "Свернуть все": "Collapse all",
    "Щёлкните, чтобы свернуть или развернуть список материала": "Click to collapse or expand this material",
    "Новые файлы будут добавляться в материал": "New files will go to material",
    "отступ от края больше размера листа.": "edge margin is larger than the sheet.",
    "Файлы уже есть и будут заменены:": "These files already exist and will be replaced:",
    "Масштаб 1:1, миллиметры.": "Scale 1:1, millimetres.",
    "Материал, параметры которого показаны ниже. В него же попадают новые файлы.\nУ каждого материала свой размер листа, отступы, лимит листов и направление текстуры.":
        "Material whose parameters are shown below; new files are added to it.\nEach material has its own sheet size, margins, sheet limit and grain direction.",
    "Списки материалов: группы, цвета и текстуры (Ctrl+M)": "Material lists: groups, colours and textures (Ctrl+M)",
})

EN.update({
    "Вдоль длины": "Along length", "Вдоль ширины": "Along width", "Текстура листа": "Sheet grain",
    "Лимит листов": "Sheet limit", "Лимит (комплекты)": "Limit (kits)", "Зазор между деталями": "Gap between parts",
    "Упрощение DXF": "DXF simplify", "сколько нужно": "as needed",
    "Материал вкладки": "Tab material", "Перенесено в материал": "Moved to material",
    "раскладка готова": "layout ready", "Закрыть вкладку": "Close tab", "Новая вкладка": "New tab", "Вкладка": "Tab",
    "Последнюю вкладку закрыть нельзя.": "The last tab cannot be closed.",
    "Все материалы из списка уже открыты. Добавьте материал: «Материалы → Списки материалов…».":
        "All materials are already open. Add one via Materials → Material lists….",
    "Этот материал уже открыт в другой вкладке. Перенесите позиции туда правой кнопкой: «Перенести в материал».":
        "This material is already open in another tab. Move items there with right-click → Move to material.",
    "Перенести в": "Move to", "Удалить позиции": "Delete items", "Отмена": "Cancel",
    "Какие листы раскладывать": "Which sheets to nest",
    "Отметьте вкладки (материалы), для которых нужна раскладка:": "Tick the tabs (materials) to nest:",
    "Новая вкладка: ещё один материал со своим листом и своим списком деталей":
        "New tab: another material with its own sheet and parts list",
})

EN.update({
    "Авто": "Auto", "авто": "auto", "Автоподбор": "Auto-fill", "Кромка": "Edge banding",
    "сверху": "top", "снизу": "bottom", "слева": "left", "справа": "right", "Снять кромку": "Clear edges",
    "Кромка обновлена (видна на картах в PDF-отчёте).": "Edges updated (shown on the PDF cutting maps).",
    "Новый проект": "New project", "Закрыть проект": "Close project", "Открыть проект…": "Open project…",
    "Без проекта": "No project", "Создать проект": "Create project", "Изменить…": "Change…",
    "Папка проектов": "Projects folder", "Папка проектов…": "Projects folder…",
    "Название проекта:": "Project name:", "Проект ещё не сохранён": "Project is not saved yet",
    "Назовите проект — файл проекта создастся сам в папке проектов.":
        "Name the project — its file will be created in the projects folder.",
    "есть несохранённые изменения. Сохранить проект?": "has unsaved changes. Save the project?",
    "Сохранить": "Save", "Не сохранять": "Don't save", "Выход": "Exit",
    "Ядерная кнопка": "Nuclear button", "Ядерная кнопка: стереть весь проект…": "Nuclear button: erase whole project…",
    "Стереть весь проект?": "Erase the whole project?",
    "Файлы, позиции, раскладки и вкладки материалов будут удалены. Файл проекта на диске не изменится, пока вы не сохраните.":
        "Files, parts, layouts and material tabs will be removed. The project file on disk stays unchanged until you save.",
    "Да, бабахнуть!": "Yes, blast it!", "Нет, я передумал": "No, I changed my mind", "Бабах! Проект стёрт.": "Boom! Project erased.",
    "Проект создан": "Project created", "Отчёт PDF": "PDF report",
    "Не удалось создать файл проекта в папке": "Could not create the project file in",
    "Проект создан без файла: сохраните его через «Сохранить как…».": "Project created without a file: use Save as….",
    "Новый проект (Ctrl+N)": "New project (Ctrl+N)",
})

EN.update({
    "Отдельные детали": "Standalone parts",
    "Блок-комплект": "Kit block",
    "Блок-комплект. Правый клик — переименовать или разобрать.": "Kit block. Right-click to rename or dissolve.",
    "комплектов: ": "kits: ",
    "компл.": "kits",
    "Автоподбор числа комплектов блока: сколько целых комплектов поместится на листы (лимит листов — справа). "
    "Блоки подбираются первыми, отдельные детали с «Авто» добирают остаток.":
        "Auto kit count: how many whole kits fit the sheets (sheet limit is on the right). "
        "Blocks are filled first, standalone Auto parts fill the remainder.",
    "Деталей этой позиции в ОДНОМ комплекте блока": "Pieces of this part in ONE kit of the block",
    "Название блока (выберите существующий или введите новое):": "Block name (pick an existing one or type a new one):",
    "Блок с таким названием уже есть в материале": "A block with this name already exists in material",
    "Выберите другое название.": "Choose another name.",
    "В блок-комплект: галочка откроет окно с названием блока": "Add to kit block: ticking opens the block-name dialog",
    "Переименовать блок": "Rename block",
    "Новое название:": "New name:",
    "Блок с таким названием уже есть.": "A block with this name already exists.",
    "Переименовать блок…": "Rename block…",
    "Разобрать блок (детали станут отдельными)": "Dissolve block (parts become standalone)",
    "Собрать в блок-комплект…": "Group into kit block…",
    "Убрать из блока": "Remove from block",
})

EN.update({
    "также": "also",
    "резерв для отдельных деталей: ": "reserve for standalone parts: ",
    "Автоподбор блоков не займёт эту долю листов — её добирают отдельные детали с «Авто». 0 — блоки берут всё, что поместится.":
        "Auto-kit blocks will not take this share of the sheets — standalone Auto parts fill it. 0 — blocks take all that fits.",
    "Материал по толщине слоя": "Material by layer thickness",
    "Толщина, мм (0 — не задана)": "Thickness, mm (0 — not set)",
})

EN.update({
    "Сначала добавьте чертежи деталей (DXF) — спецификация применяется к ним.": "Add part drawings (DXF) first — the spec is applied to them.",
    "Создан материал": "Material created",
    "размер листа поправьте в «Материалы»": "adjust the sheet size in Materials",
    "Нет чертежа с такими размерами": "No drawing with these dimensions",
    "Пазы по спецификации (в DXF — слои NZ_…)": "Grooves per spec (in DXF — NZ_… layers)",
    "Кромка: L1 — нижняя/левая, L2 — верхняя/правая сторона по длине; W1 — левая/нижняя, W2 — правая/верхняя по ширине. "
    "Если стороны перепутаны — поправьте правым кликом по детали → «Кромка».":
        "Edging: L1 — bottom/left, L2 — top/right along the length; W1 — left/bottom, W2 — right/top along the width. "
        "If sides are swapped, fix via right-click → Edging.",
})

EN.update({"В этом материале файлов нет": "No files in this material"})

EN.update({
    "Снять текстуру со всех деталей (все материалы)": "Clear texture on all parts (all materials)",
    "Включить текстуру у всех деталей (все материалы)": "Enable texture on all parts (all materials)",
    "Текстура включена у деталей": "Texture enabled on parts",
    "Текстура снята с деталей": "Texture cleared on parts",
})
