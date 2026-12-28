/* FS8C MPA telecommand tool: build TC frames as hex, explain TC frames given as hex. No serial port yet.
 *
 *   gcc -std=c99 -O2 -o mpa_tc mpa_tc.c tc_codec.c
 */
#include "tc_codec.h"
#include "tm_codec.h"

#include <errno.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { EXIT_BAD_FRAME = 1, EXIT_USAGE = 2 };

static const char USAGE[] =
    "mpa_tc encode <command> [key=value ...]   print the frame as hex\n"
    "mpa_tc decode [hex ...]                   explain TC and TM frames; reads stdin when no hex is given\n"
    "mpa_tc channels                           list the ADC channel numbers used by mask=\n"
    "\n"
    "commands (numbers: decimal or 0x hex; [ ] = optional, default 0)\n"
    "  clk | standby | working | clear_faults | atten_in | atten_out\n"
    "  hk          period=0..255               unit 0.1 s, 0 = stop\n"
    "  sw          mode=stop|real|test\n"
    "  sel_obc     obc=A|B\n"
    "  deb         code=0xAA\n"
    "  adc_set     times=0..255 mask=none|all|1,5,40 [seq=]     times=0: mask stays until changed\n"
    "  hv_set      duration=0..255 times=0..65535 [all=TOP/BOTTOM] [set1=TOP/BOTTOM ... set20=]     volts, 0..2000\n"
    "  sad         year= day= hour= minute= second= [subsecond=] x= y= z= q1= q2= q3= q4= [seq=]     day = day of year\n"
    "  ssd_hv_set  duration=0..255 voltage=30..80 [seq=]\n";

/* mask channel order, sheet TM, Analog_SoH */
static const char *const CHANNELS[40] = {
    "DAP 5V",        "DAP 3V3",      "DAP 2V5",        "DAP 1V2",      "DAP I 5V",   "DAP I 3V3",  "DAP I 2V5",   "DAP I 1V2",
    "DAP TMP1",      "DAP TMP2",     "DAP TMP3",       "DAP TMP4",     "PSU 15V",    "PSU 3V3",    "PSU 6V",      "PSU I 15V",
    "PSU I 3V3",     "PSU I 6V",     "PSU 5V",         "PSU I 5V",     "PSU N15V",   "PSU N6V",    "PSU I N15V",  "PSU I N6V",
    "PSU 12V",       "PSU N12V",     "PSU I 12V",      "PSU I N12V",   "PSU I 3V3 Out2", "PSU 3V3 Out2", "PSU I 3V3 Out1", "PSU 3V3 Out1",
    "PSU TMP1",      "PSU TMP2",     "PSU TMP3",       "PSU TMP4",     "HVPS TMP2",  "HVPS TMP1",  "AFEC TMP1",   "AFEC TMP2",
};

static const struct {
    const char *name;
    uint8_t apid;
} COMMANDS[] = {
    {"clk", TC_CLK},           {"standby", TC_STANDBY},   {"working", TC_WORKING},     {"adc_set", TC_ADC_SET},
    {"clear_faults", TC_CLEAR_FAULTS}, {"hk", TC_HK},     {"sw", TC_SW},               {"atten_in", TC_ATTEN_IN},
    {"atten_out", TC_ATTEN_OUT}, {"hv_set", TC_HV_SET},   {"sad", TC_CMD_SAD},         {"sel_obc", TC_SEL_OBC},
    {"deb", TC_DEB},           {"ssd_hv_set", TC_SSD_HV_SET},
};
enum { COMMAND_COUNT = sizeof COMMANDS / sizeof COMMANDS[0] };

static void die(const char *format, ...)
{
    va_list args;
    va_start(args, format);
    fputs("error: ", stderr);
    vfprintf(stderr, format, args);
    fputs("\n", stderr);
    va_end(args);
    exit(EXIT_USAGE);
}

/* ---- key=value arguments ---- */

static char **options;
static int option_count;

/* returns the value and consumes the option; NULL if absent */
static const char *take_optional(const char *key)
{
    size_t n = strlen(key);
    const char *value = NULL;
    int i;
    for (i = 0; i < option_count; i++) {
        if (options[i] == NULL || strncmp(options[i], key, n) != 0 || options[i][n] != '=') continue;
        if (value != NULL) die("%s= given twice", key);
        value = options[i] + n + 1;
        options[i] = NULL;
    }
    return value;
}

static const char *take(const char *key)
{
    const char *value = take_optional(key);
    if (value == NULL) die("missing %s=", key);
    return value;
}

static long parse_int(const char *key, const char *text, long min, long max)
{
    int base = strncmp(text, "0x", 2) == 0 || strncmp(text, "0X", 2) == 0 ? 16 : 10; /* not base 0: 010 must be ten */
    char *end;
    long value;
    errno = 0;
    value = strtol(text, &end, base);
    if (end == text || *end != '\0' || errno != 0 || value < min || value > max) die("%s=%s: need a whole number %ld..%ld", key, text, min, max);
    return value;
}

static uint8_t take_u8(const char *key) { return (uint8_t)parse_int(key, take(key), 0, 255); }
static uint16_t take_u16(const char *key) { return (uint16_t)parse_int(key, take(key), 0, 65535); }

static uint8_t take_u8_or_zero(const char *key)
{
    const char *text = take_optional(key);
    return text == NULL ? 0 : (uint8_t)parse_int(key, text, 0, 255);
}

static float take_float(const char *key)
{
    const char *text = take(key);
    char *end;
    float value = strtof(text, &end);
    if (end == text || *end != '\0' || !isfinite(value)) die("%s=%s: need a number", key, text);
    return value;
}

static uint64_t take_mask(void)
{
    const char *text = take("mask");
    char list[256], *item;
    uint64_t mask = 0;
    if (strcmp(text, "none") == 0) return 0;
    if (strcmp(text, "all") == 0) return TC_ADC_ALL;
    if (*text == '\0' || strlen(text) >= sizeof list) die("mask=%s: need none, all or a list like 1,5,40", text);
    strcpy(list, text);
    for (item = strtok(list, ","); item != NULL; item = strtok(NULL, ",")) mask |= TC_ADC_CHANNEL(parse_int("mask", item, 1, 40));
    if (mask == 0) die("mask=%s: no channel in the list", text);
    return mask;
}

/* TOP/BOTTOM volts */
static int take_pair(const char *key, uint16_t *top, uint16_t *bottom)
{
    const char *text = take_optional(key), *slash;
    char first[16];
    if (text == NULL) return 0;
    slash = strchr(text, '/');
    if (slash == NULL || (size_t)(slash - text) >= sizeof first) die("%s=%s: need TOP/BOTTOM, e.g. 200/200", key, text);
    memcpy(first, text, (size_t)(slash - text));
    first[slash - text] = '\0';
    *top = (uint16_t)parse_int(key, first, 0, TC_HV_MAX_V);
    *bottom = (uint16_t)parse_int(key, slash + 1, 0, TC_HV_MAX_V);
    return 1;
}

/* ---- encode ---- */

static void take_command_fields(tc_command_t *cmd)
{
    static const char *const AXES[] = {"x", "y", "z"}, *const QUATERNION[] = {"q1", "q2", "q3", "q4"};
    const char *text;
    char key[8];
    uint16_t top = 0, bottom = 0;
    unsigned i;

    switch (cmd->apid) {
    case TC_HK:
        cmd->u.arg = take_u8("period");
        break;
    case TC_SW:
        text = take("mode");
        if (strcmp(text, "stop") == 0) cmd->u.arg = 0x00;
        else if (strcmp(text, "real") == 0) cmd->u.arg = 0x01;
        else if (strcmp(text, "test") == 0) cmd->u.arg = 0xFF;
        else die("mode=%s: need stop, real or test", text);
        break;
    case TC_SEL_OBC:
        text = take("obc");
        if (strcmp(text, "A") == 0) cmd->u.arg = 0xCA;
        else if (strcmp(text, "B") == 0) cmd->u.arg = 0xCB;
        else die("obc=%s: need A or B", text);
        break;
    case TC_DEB:
        cmd->u.arg = take_u8("code");
        break;
    case TC_ADC_SET:
        cmd->u.adc_set.detection_times = take_u8("times");
        cmd->u.adc_set.mask = take_mask();
        cmd->u.adc_set.sequence = take_u8_or_zero("seq");
        break;
    case TC_HV_SET:
        cmd->u.hv_set.duration_s = take_u8("duration");
        cmd->u.hv_set.times = take_u16("times");
        take_pair("all", &top, &bottom);
        for (i = 0; i < TC_HV_SETS; i++) {
            uint16_t set_top = top, set_bottom = bottom;
            sprintf(key, "set%u", i + 1);
            take_pair(key, &set_top, &set_bottom);
            cmd->u.hv_set.set[i].top_v = set_top;
            cmd->u.hv_set.set[i].bottom_v = set_bottom;
        }
        break;
    case TC_CMD_SAD:
        cmd->u.sad.year = take_u16("year");
        cmd->u.sad.day = (uint16_t)parse_int("day", take("day"), 1, 366);
        cmd->u.sad.hour = (uint8_t)parse_int("hour", take("hour"), 0, 23);
        cmd->u.sad.minute = (uint8_t)parse_int("minute", take("minute"), 0, 59);
        cmd->u.sad.second = (uint8_t)parse_int("second", take("second"), 0, 60); /* 60 = UTC leap second */
        cmd->u.sad.subsecond = take_u8_or_zero("subsecond");
        for (i = 0; i < 3; i++) cmd->u.sad.position_m[i] = (int32_t)parse_int(AXES[i], take(AXES[i]), INT32_MIN, INT32_MAX);
        for (i = 0; i < 4; i++) cmd->u.sad.q[i] = take_float(QUATERNION[i]);
        cmd->u.sad.sequence = take_u8_or_zero("seq");
        break;
    case TC_SSD_HV_SET:
        cmd->u.ssd_hv_set.duration_s = take_u8("duration");
        cmd->u.ssd_hv_set.voltage_v = (uint8_t)parse_int("voltage", take("voltage"), TC_SSD_HV_MIN_V, TC_SSD_HV_MAX_V);
        cmd->u.ssd_hv_set.sequence = take_u8_or_zero("seq");
        if (cmd->u.ssd_hv_set.duration_s == 0) {
            fputs("warning: spec says duration=0 stops the SSD HV, but flight ssd_hv_set.c keeps it ON; use standby to switch it off\n", stderr);
        }
        break;
    default:
        break; /* fixed code, filled in by tc_encode */
    }
}

static int run_encode(int argc, char **argv)
{
    uint8_t frame[TC_MAX_FRAME];
    tc_command_t cmd;
    size_t n, i;
    int c;

    if (argc < 1) die("encode: which command? run mpa_tc for the list");
    memset(&cmd, 0, sizeof cmd);
    for (c = 0; c < COMMAND_COUNT && strcmp(argv[0], COMMANDS[c].name) != 0; c++) {}
    if (c == COMMAND_COUNT) die("unknown command %s", argv[0]);
    cmd.apid = COMMANDS[c].apid;

    options = argv + 1;
    option_count = argc - 1;
    take_command_fields(&cmd);
    for (c = 0; c < option_count; c++) {
        if (options[c] != NULL) die("%s: not an option of %s", options[c], argv[0]);
    }

    n = tc_encode(&cmd, frame, sizeof frame);
    if (n == 0) die("%s: value not allowed by the spec", argv[0]); /* reached by deb code= */
    for (i = 0; i < n; i++) printf("%02X", frame[i]);
    putchar('\n');
    return 0;
}

/* ---- decode ---- */

/* Where received bytes come from. The decode loop knows only this, so a serial port is one more source, not a second loop. */
enum { SOURCE_END = -1, SOURCE_BAD = -2 };
typedef struct byte_source {
    int (*next)(struct byte_source *self); /* 0..255, SOURCE_END or SOURCE_BAD */
} byte_source_t;

/* hex text from the command line or a file; spaces, commas and 0x prefixes allowed */
typedef struct {
    byte_source_t base; /* first member: self casts back */
    char **args;
    int arg_count;
    const char *at;
    FILE *file; /* used when there are no args */
} hex_source_t;

static int next_char(hex_source_t *source)
{
    if (source->file != NULL) return fgetc(source->file);
    if (source->at != NULL && *source->at != '\0') return (unsigned char)*source->at++;
    if (source->arg_count == 0) return EOF;
    source->arg_count--;
    source->at = *source->args++;
    return ' ';
}

static int hex_digit(int c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static int hex_next(byte_source_t *self)
{
    hex_source_t *source = (hex_source_t *)self;
    int high, low;
    for (;;) {
        do high = next_char(source); while (high == ' ' || high == '\t' || high == '\r' || high == '\n' || high == ',');
        if (high == EOF) return SOURCE_END;
        low = next_char(source);
        if (high == '0' && (low == 'x' || low == 'X')) continue;
        if (hex_digit(high) < 0 || hex_digit(low) < 0) return SOURCE_BAD;
        return hex_digit(high) << 4 | hex_digit(low);
    }
}

static void print_command(const tc_command_t *cmd)
{
    unsigned i;
    int c;

    for (c = 0; COMMANDS[c].apid != cmd->apid; c++) {}
    printf("%s (0x%02X)", COMMANDS[c].name, cmd->apid);
    switch (cmd->apid) {
    case TC_HK:
        printf(" period=%u (%.1f s)\n", cmd->u.arg, cmd->u.arg * 0.1);
        break;
    case TC_SW:
        printf(" mode=%s\n", cmd->u.arg == 0 ? "stop" : cmd->u.arg == 1 ? "real" : "test");
        break;
    case TC_SEL_OBC:
        printf(" obc=%c\n", cmd->u.arg == 0xCA ? 'A' : 'B');
        break;
    case TC_DEB:
        printf(" code=0x%02X\n", cmd->u.arg);
        break;
    case TC_ADC_SET:
        printf(" times=%u seq=%u\n", cmd->u.adc_set.detection_times, cmd->u.adc_set.sequence);
        for (i = 1; i <= 40; i++) {
            if (cmd->u.adc_set.mask & TC_ADC_CHANNEL(i)) printf("  masked %2u %s\n", i, CHANNELS[i - 1]);
        }
        if (cmd->u.adc_set.mask == 0) puts("  no channel masked");
        break;
    case TC_HV_SET:
        printf(" duration=%u times=%u\n", cmd->u.hv_set.duration_s, cmd->u.hv_set.times);
        for (i = 0; i < TC_HV_SETS; i++) printf("  set%-2u top %4u V  bottom %4u V\n", i + 1, cmd->u.hv_set.set[i].top_v, cmd->u.hv_set.set[i].bottom_v);
        break;
    case TC_CMD_SAD:
        printf(" seq=%u\n  UTC %u day %u %02u:%02u:%02u subsecond %u/256\n", cmd->u.sad.sequence, cmd->u.sad.year, cmd->u.sad.day,
               cmd->u.sad.hour, cmd->u.sad.minute, cmd->u.sad.second, cmd->u.sad.subsecond);
        printf("  ECI x=%ld y=%ld z=%ld m\n", (long)cmd->u.sad.position_m[0], (long)cmd->u.sad.position_m[1], (long)cmd->u.sad.position_m[2]);
        printf("  q1=%.7g q2=%.7g q3=%.7g q4=%.7g\n", cmd->u.sad.q[0], cmd->u.sad.q[1], cmd->u.sad.q[2], cmd->u.sad.q[3]);
        break;
    case TC_SSD_HV_SET:
        printf(" duration=%u voltage=%u seq=%u\n", cmd->u.ssd_hv_set.duration_s, cmd->u.ssd_hv_set.voltage_v, cmd->u.ssd_hv_set.sequence);
        break;
    default:
        putchar('\n');
        break;
    }
}

static void print_time(const char *label, const uint8_t *t)
{
    unsigned year = t[0] * 256u + t[1], day = t[2] * 256u + t[3];

    if (year == 0 && day == 0) printf("%snot set", label); /* the firmware sends zeros until it has received a time */
    else printf("%sUTC %u day %u %02u:%02u:%02u.%03u", label, year, day, t[4], t[5], t[6], t[7] * 1000u / 256u);
}

static void print_digital_hk(const uint8_t *f)
{
    static const char *const TEMPS[4] = {"DAP temp", "PSU temp", "HVPS temp", "AFEC temp"};
    static const char *const COUNTERS[8] = {"ADC faults", "bad header", "bad type", "bad data length", "bad arg values", "bad checksum", "bad trailer", "commands received"};
    unsigned i, masked = 0;

    printf("  mode               %s\n", f[14] == 0 ? "standby" : f[14] == 1 ? "working" : "unknown");
    for (i = 0; i < 4; i++) printf("  %-18s %s\n", TEMPS[i], f[15 + i] ? "OK" : "out of range");
    printf("  %-18s %s\n", "voltage, current", f[19] ? "OK" : "out of range");
    printf("  %-18s %s\n", "attenuator", f[20] ? "open" : "closed");
    printf("  %-18s %s\n", "time received", f[21] ? "no" : "yes");
    printf("  %-18s 0x%02X 0x%02X\n", "power off flags", f[22], f[72]);
    printf("  %-18s 0x%02X\n", "SW period", f[23]);
    printf("  %-18s %.1f s\n", "HK period", f[24] * 0.1);
    printf("  %-18s %u\n", "error", f[25]);
    for (i = 0; i < 8; i++) printf("  %-18s %u\n", COUNTERS[i], f[31 + 2 * i] * 256u + f[32 + 2 * i]);
    printf("  %-18s %s\n", "OBC", f[71] == 0 ? "A" : f[71] == 1 ? "B" : "unknown");
    print_time("  last SSD IP call   ", f + 47);
    print_time("\n  last TM sent       ", f + 55);
    print_time("\n  last TC received   ", f + 63);
    putchar('\n');
    for (i = 1; i <= 40; i++) { /* mask bytes 26..30 in ADC_SET order: byte 30 = channels 1..8 */
        if (f[30 - (i - 1) / 8] >> ((i - 1) % 8) & 1) masked++, printf("  masked %2u %s\n", i, CHANNELS[i - 1]);
    }
    if (masked == 0) puts("  no channel masked");
}

static void print_telemetry(const uint8_t *f)
{
    const char *unit;
    unsigned    i;

    switch (f[5]) {
    case TM_TIME_LOG:
        printf("time_log (0x20) seq=%u", f[6]);
        print_time(" ", f + 7);
        putchar('\n');
        break;
    case TM_DIGITAL_HK:
        print_time("digital_hk (0x21) ", f + 6);
        putchar('\n');
        print_digital_hk(f);
        break;
    case TM_ANALOG_SOH:
        printf("analog_soh (0x22) seq=%u", f[94]);
        print_time(" ", f + 6);
        putchar('\n');
        for (i = 1; i <= TM_CHANNELS; i++) {
            double value = tm_analog_value(f, i, &unit);
            printf("  %2u %-14s %9.3f %s\n", i, CHANNELS[i - 1], value, unit);
        }
        break;
    default:
        printf("hv_feedback (0x23) seq=%u", f[20]);
        print_time(" ", f + 6);
        putchar('\n');
        for (i = 1; i <= 3; i++) printf("  HV%u Ref %9.3f V\n", i, tm_hv_ref(f, i));
        break;
    }
}

static int decode_stream(byte_source_t *source)
{
    static const char *const ERRORS[] = {
        [TC_ERR_HEADER] = "bad header",     [TC_ERR_TYPE] = "unknown type or ApID", [TC_ERR_LENGTH] = "wrong length",
        [TC_ERR_CHECKSUM] = "bad checksum", [TC_ERR_TRAILER] = "bad trailer",                  [TC_ERR_ARG] = "value out of range",
    };
    static const char *const TM_ERRORS[] = {
        [TM_ERR_APID] = "unknown TM ApID", [TM_ERR_LENGTH] = "wrong length", [TM_ERR_CHECKSUM] = "bad checksum", [TM_ERR_TRAILER] = "bad trailer",
    };
    tm_decoder_t tm;
    int in_tm = 0;       /* the TC decoder rests while a TM frame passes */
    unsigned recent = 0; /* last 3 bytes */
    tc_decoder_t dec;
    tc_command_t cmd;
    unsigned long count = 0, good = 0, bad = 0;
    int byte;

    tc_decoder_reset(&dec);
    while ((byte = source->next(source)) >= 0) {
        tc_status_t status;
        count++;
        if (in_tm) {
            tm_status_t tm_status = tm_decoder_feed(&tm, (uint8_t)byte);
            in_tm = tm_status == TM_PENDING;
            if (tm_status == TM_OK) {
                good++;
                print_telemetry(tm.frame);
            } else if (!in_tm) {
                bad++;
                printf("error at byte %lu (0x%02X): %s\n", count, (unsigned)byte, TM_ERRORS[tm_status]);
            }
            recent = 0;
            continue;
        }
        status = tc_decoder_feed(&dec, (uint8_t)byte, &cmd);
        recent = (recent << 8 | (unsigned)byte) & 0xFFFFFFu;
        if (status == TC_ERR_TYPE && recent == (0x55AA00u | TM_TYPE)) { /* refused by the TC decoder right behind the header: a TM frame */
            tm_decoder_start(&tm);
            in_tm = 1;
            continue;
        }
        if (status == TC_OK) {
            good++;
            print_command(&cmd);
        } else if (status != TC_PENDING) {
            bad++;
            printf("error at byte %lu (0x%02X): %s\n", count, (unsigned)byte, ERRORS[status]);
        }
    }
    if (byte == SOURCE_BAD) die("input after byte %lu is not hex", count);
    if (in_tm || tc_decoder_busy(&dec)) {
        bad++;
        printf("error after byte %lu: frame not complete\n", count);
    } else if (good + bad == 0) {
        bad++;
        puts("no frame found");
    }
    return bad == 0 ? 0 : EXIT_BAD_FRAME;
}

static int run_decode(int argc, char **argv)
{
    hex_source_t source = {{hex_next}, NULL, 0, NULL, NULL};
    source.args = argv;
    source.arg_count = argc;
    source.file = argc == 0 ? stdin : NULL;
    return decode_stream(&source.base);
}

int main(int argc, char **argv)
{
    int i;
    if (argc >= 2 && strcmp(argv[1], "encode") == 0) return run_encode(argc - 2, argv + 2);
    if (argc >= 2 && strcmp(argv[1], "decode") == 0) return run_decode(argc - 2, argv + 2);
    if (argc == 2 && strcmp(argv[1], "channels") == 0) {
        for (i = 0; i < 40; i++) printf("%2d %s\n", i + 1, CHANNELS[i]);
        return 0;
    }
    fputs(USAGE, stderr);
    return EXIT_USAGE;
}
