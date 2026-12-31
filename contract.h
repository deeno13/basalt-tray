#pragma once
// Everything the Blood side and the C side must agree on. contract.blood holds the same names,
// and contract_tests.blood reads this file and fails when the two differ.

// What tray_next() returns. A command chosen in the panel arrives as COMMAND plus its number.
enum { QUIT, TICK, DONE, SHOW_MENU, OPEN_WEB, SHOW_MODELS, SHOW_COMMANDS, COMMAND = 1000 };

// Commands. FIRST_MODEL and up load the model at that place in the config.
enum { START = 2, STOP, LOAD, UNLOAD, STOP_EXIT, CONFIG = 8, LOGS, EXIT, FOLDER, AUTOSTART, FIRST_MODEL = 100 };

// Flags on a list item. A group starts below a divider.
enum { ITEM_DISABLED = 1, ITEM_GROUP = 2, ITEM_ADAPTER = 4, ITEM_CHECKED = 8 };

// One list item. Its text starts at labels[label] and ends with a NUL.
typedef struct { unsigned id, flags, label; } Row;

// The state color of the tray icon and the panel: gray, orange or green.
enum { OFF, IDLE, LOADED };

// The numbers in one snapshot, all doubles. A negative one is a missing reading.
enum { VRAM, VRAM_CAP, RAM, RAM_CAP, DECODE, PREFILL, GPU, CPU, TEMP_C, WATTS, QUEUE,
       DECODE_LAST, PREFILL_LAST, WATTS_CAP, KV, KV_CAP, REUSE, REQUESTS, ANSWERED, VALUE_COUNT };
