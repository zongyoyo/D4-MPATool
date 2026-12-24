/* Host test for tc_codec. Build + run:
 *   gcc -std=c99 -Wall -Wextra -o test_tc_codec test_tc_codec.c tc_codec.c && ./test_tc_codec
 */
#include "tc_codec.h"

#include <stdio.h>
#include <string.h>

static int checks, failures;

#define CHECK(cond) \
    do { \
        checks++; \
        if (!(cond)) { \
            failures++; \
            printf("FAIL line %d: %s\n", __LINE__, #cond); \
        } \
    } while (0)

/* sample frames copied from FS8C_TC v2.5.1, sheet TC */
#define SAD_FRAME "55AA1100281A07EB014F0C1E1E000068F330000F42400007A1203F6C835E00000000000000003EC3EF140051FBF2"
#define HV_10_X_00C8 "00C800C800C800C800C800C800C800C800C800C8"
#define HV_FRAME "55AA11005619FFFFFF" HV_10_X_00C8 HV_10_X_00C8 HV_10_X_00C8 HV_10_X_00C8 "BDFBF2"

static const char *const SAMPLES[] = {
    "55AA110004101035FBF2", "55AA110004114D73FBF2", "55AA11000412D4FBFBF2", "55AA11000A131E0000000000004CFBF2",
    "55AA11000414CFF8FBF2", "55AA11000415325CFBF2", "55AA11000416012CFBF2", "55AA110004176692FBF2",
    "55AA110004185582FBF2", HV_FRAME,               SAD_FRAME,              "55AA1100041BCAFAFBF2",
    "55AA1100041CAADBFBF2", "55AA1100061DFF1E0051FBF2", "55AA1100061DFF500083FBF2",
};
enum { SAMPLE_COUNT = sizeof SAMPLES / sizeof SAMPLES[0] };

static size_t from_hex(const char *hex, uint8_t *out)
{
    size_t n = 0;
    unsigned value;
    for (; sscanf(hex, "%2x", &value) == 1; hex += 2) out[n++] = (uint8_t)value;
    return n;
}

/* feed all bytes; returns last non-pending status, counts them in *events */
static tc_status_t feed(tc_decoder_t *dec, const uint8_t *bytes, size_t n, tc_command_t *cmd, int *events)
{
    tc_status_t last = TC_PENDING;
    size_t i;
    *events = 0;
    for (i = 0; i < n; i++) {
        tc_status_t status = tc_decoder_feed(dec, bytes[i], cmd);
        if (status != TC_PENDING) {
            last = status;
            (*events)++;
        }
    }
    return last;
}

static tc_status_t decode_hex(const char *hex, tc_command_t *cmd)
{
    uint8_t bytes[256];
    size_t n = from_hex(hex, bytes);
    tc_decoder_t dec;
    int events;
    tc_decoder_reset(&dec);
    return feed(&dec, bytes, n, cmd, &events);
}

static int encodes_to(const tc_command_t *cmd, const char *hex)
{
    uint8_t want[TC_MAX_FRAME], got[TC_MAX_FRAME];
    size_t n = from_hex(hex, want);
    return tc_encode(cmd, got, sizeof got) == n && memcmp(got, want, n) == 0;
}

static tc_command_t simple(uint8_t apid, uint8_t arg)
{
    tc_command_t cmd;
    memset(&cmd, 0, sizeof cmd);
    cmd.apid = apid;
    cmd.u.arg = arg;
    return cmd;
}

/* commands built from field values, compared with the spec's frames */
static void test_encode_samples(void)
{
    tc_command_t cmd;
    unsigned i;

    cmd = simple(TC_CLK, 0);          CHECK(encodes_to(&cmd, SAMPLES[0]));
    cmd = simple(TC_STANDBY, 0);      CHECK(encodes_to(&cmd, SAMPLES[1]));
    cmd = simple(TC_WORKING, 0);      CHECK(encodes_to(&cmd, SAMPLES[2]));
    cmd = simple(TC_CLEAR_FAULTS, 0); CHECK(encodes_to(&cmd, SAMPLES[4]));
    cmd = simple(TC_HK, 50);          CHECK(encodes_to(&cmd, SAMPLES[5]));
    cmd = simple(TC_SW, 1);           CHECK(encodes_to(&cmd, SAMPLES[6]));
    cmd = simple(TC_ATTEN_IN, 0);     CHECK(encodes_to(&cmd, SAMPLES[7]));
    cmd = simple(TC_ATTEN_OUT, 0);    CHECK(encodes_to(&cmd, SAMPLES[8]));
    cmd = simple(TC_SEL_OBC, 0xCA);   CHECK(encodes_to(&cmd, SAMPLES[11]));
    cmd = simple(TC_DEB, 0xAA);       CHECK(encodes_to(&cmd, SAMPLES[12]));

    cmd = simple(TC_ADC_SET, 0);
    cmd.u.adc_set.detection_times = 30;
    CHECK(encodes_to(&cmd, SAMPLES[3]));

    cmd = simple(TC_HV_SET, 0);
    cmd.u.hv_set.duration_s = 255;
    cmd.u.hv_set.times = 65535;
    for (i = 0; i < TC_HV_SETS; i++) cmd.u.hv_set.set[i].top_v = cmd.u.hv_set.set[i].bottom_v = 200;
    CHECK(encodes_to(&cmd, HV_FRAME));

    cmd = simple(TC_CMD_SAD, 0);
    cmd.u.sad.year = 2027;
    cmd.u.sad.day = 335;
    cmd.u.sad.hour = 12;
    cmd.u.sad.minute = 30;
    cmd.u.sad.second = 30;
    cmd.u.sad.position_m[0] = 6878000;
    cmd.u.sad.position_m[1] = 1000000;
    cmd.u.sad.position_m[2] = 500000;
    cmd.u.sad.q[0] = 0.9238795f;
    cmd.u.sad.q[3] = 0.3826834f;
    CHECK(encodes_to(&cmd, SAD_FRAME));

    cmd = simple(TC_SSD_HV_SET, 0);
    cmd.u.ssd_hv_set.duration_s = 255;
    cmd.u.ssd_hv_set.voltage_v = 30;
    CHECK(encodes_to(&cmd, SAMPLES[13]));
    cmd.u.ssd_hv_set.voltage_v = 80;
    CHECK(encodes_to(&cmd, SAMPLES[14]));
}

static void test_decode_samples(void)
{
    tc_command_t cmd;
    unsigned i;

    for (i = 0; i < SAMPLE_COUNT; i++) {
        CHECK(decode_hex(SAMPLES[i], &cmd) == TC_OK);
        CHECK(encodes_to(&cmd, SAMPLES[i]));
    }
    CHECK(decode_hex(SAD_FRAME, &cmd) == TC_OK);
    CHECK(cmd.apid == TC_CMD_SAD && cmd.u.sad.year == 2027 && cmd.u.sad.day == 335);
    CHECK(cmd.u.sad.hour == 12 && cmd.u.sad.minute == 30 && cmd.u.sad.second == 30);
    CHECK(cmd.u.sad.position_m[0] == 6878000 && cmd.u.sad.position_m[1] == 1000000 && cmd.u.sad.position_m[2] == 500000);
    CHECK(cmd.u.sad.q[0] == 0.9238795f && cmd.u.sad.q[1] == 0.0f && cmd.u.sad.q[2] == 0.0f && cmd.u.sad.q[3] == 0.3826834f);

    CHECK(decode_hex(HV_FRAME, &cmd) == TC_OK);
    CHECK(cmd.u.hv_set.duration_s == 255 && cmd.u.hv_set.times == 65535);
    CHECK(cmd.u.hv_set.set[0].top_v == 200 && cmd.u.hv_set.set[19].bottom_v == 200);
}

static void test_field_placement(void)
{
    tc_command_t cmd, back;
    uint8_t f[TC_MAX_FRAME];
    tc_decoder_t dec;
    unsigned n;
    int events;

    /* channel n: one bit, group (n-1)/8 counted back from byte#11 */
    for (n = 1; n <= 40; n++) {
        unsigned b;
        cmd = simple(TC_ADC_SET, 0);
        cmd.u.adc_set.mask = TC_ADC_CHANNEL(n);
        CHECK(tc_encode(&cmd, f, sizeof f) == 16);
        for (b = 7; b <= 11; b++) CHECK(f[b] == (b == 11 - (n - 1) / 8 ? 1u << ((n - 1) % 8) : 0u));
        tc_decoder_reset(&dec);
        CHECK(feed(&dec, f, 16, &back, &events) == TC_OK && back.u.adc_set.mask == TC_ADC_CHANNEL(n));
    }

    /* distinct values per set, so a swapped top/bottom or set order shows */
    cmd = simple(TC_HV_SET, 0);
    cmd.u.hv_set.times = 0x0102;
    for (n = 0; n < TC_HV_SETS; n++) {
        cmd.u.hv_set.set[n].top_v = (uint16_t)(1000 + n);
        cmd.u.hv_set.set[n].bottom_v = (uint16_t)(500 + n);
    }
    CHECK(tc_encode(&cmd, f, sizeof f) == 92);
    CHECK(f[7] == 0x01 && f[8] == 0x02);
    for (n = 0; n < TC_HV_SETS; n++) { /* set n: top at byte#9+4n, bottom at byte#11+4n */
        CHECK((f[9 + 4 * n] << 8 | f[10 + 4 * n]) == (int)(1000 + n));
        CHECK((f[11 + 4 * n] << 8 | f[12 + 4 * n]) == (int)(500 + n));
    }

    cmd = simple(TC_CMD_SAD, 0);
    cmd.u.sad.position_m[1] = -7000000; /* ECI coordinates go negative */
    CHECK(tc_encode(&cmd, f, sizeof f) == 46);
    tc_decoder_reset(&dec);
    CHECK(feed(&dec, f, 46, &back, &events) == TC_OK && back.u.sad.position_m[1] == -7000000);
}

static void test_rejects(void)
{
    tc_command_t cmd;
    uint8_t f[TC_MAX_FRAME];
    unsigned arg, ok;

    CHECK(decode_hex("5500", &cmd) == TC_ERR_HEADER);
    CHECK(decode_hex("55AA22", &cmd) == TC_ERR_TYPE);
    CHECK(decode_hex("55AA1100040F", &cmd) == TC_ERR_TYPE);
    CHECK(decode_hex("55AA1100041E", &cmd) == TC_ERR_TYPE);
    CHECK(decode_hex("55AA1101", &cmd) == TC_ERR_LENGTH);
    CHECK(decode_hex("55AA11000510", &cmd) == TC_ERR_LENGTH);
    CHECK(decode_hex("55AA110004101036", &cmd) == TC_ERR_CHECKSUM);
    CHECK(decode_hex("55AA110004101035FC", &cmd) == TC_ERR_TRAILER);
    CHECK(decode_hex("55AA110004101035FBF3", &cmd) == TC_ERR_TRAILER);
    CHECK(decode_hex("55AA110004114E74FBF2", &cmd) == TC_ERR_ARG);     /* Standby code 4E */
    CHECK(decode_hex("55AA1100061DFF510084FBF2", &cmd) == TC_ERR_ARG); /* SSD 81 V */

    /* accepted single-byte codes, counted from the spec: SW 3, SEL_OBC 2, DEB 13, HK any */
    for (ok = 0, arg = 0; arg < 256; arg++) { cmd = simple(TC_SW, (uint8_t)arg); ok += tc_encode(&cmd, f, sizeof f) != 0; }
    CHECK(ok == 3);
    for (ok = 0, arg = 0; arg < 256; arg++) { cmd = simple(TC_SEL_OBC, (uint8_t)arg); ok += tc_encode(&cmd, f, sizeof f) != 0; }
    CHECK(ok == 2);
    for (ok = 0, arg = 0; arg < 256; arg++) { cmd = simple(TC_DEB, (uint8_t)arg); ok += tc_encode(&cmd, f, sizeof f) != 0; }
    CHECK(ok == 13);
    for (ok = 0, arg = 0; arg < 256; arg++) { cmd = simple(TC_HK, (uint8_t)arg); ok += tc_encode(&cmd, f, sizeof f) != 0; }
    CHECK(ok == 256);

    cmd = simple(0x0F, 0);         CHECK(tc_encode(&cmd, f, sizeof f) == 0);
    cmd = simple(0x1E, 0);         CHECK(tc_encode(&cmd, f, sizeof f) == 0);
    cmd = simple(TC_CLK, 0);       CHECK(tc_encode(&cmd, f, 9) == 0);
    cmd = simple(TC_ADC_SET, 0);   cmd.u.adc_set.mask = TC_ADC_ALL + 1;        CHECK(tc_encode(&cmd, f, sizeof f) == 0);
    cmd = simple(TC_HV_SET, 0);    cmd.u.hv_set.set[19].bottom_v = 2000;       CHECK(tc_encode(&cmd, f, sizeof f) == 92);
    cmd.u.hv_set.set[19].bottom_v = 2001;                                      CHECK(tc_encode(&cmd, f, sizeof f) == 0);
    cmd = simple(TC_SSD_HV_SET, 0); cmd.u.ssd_hv_set.voltage_v = 29;           CHECK(tc_encode(&cmd, f, sizeof f) == 0);
}

/* any single wrong byte must never decode, and the next good frame must still get through */
static void test_corruption_and_resync(void)
{
    static const uint8_t noise[] = {0x00, 0xFF, 0xAA, 0x55, 0x55};
    uint8_t good[TC_MAX_FRAME], bad[TC_MAX_FRAME];
    tc_command_t cmd;
    tc_decoder_t dec;
    unsigned i, v;
    size_t n, pos;
    int events, accepted = 0, lost = 0;

    for (i = 0; i < SAMPLE_COUNT; i++) {
        n = from_hex(SAMPLES[i], good);
        for (pos = 0; pos < n; pos++) {
            for (v = 1; v < 256; v++) {
                memcpy(bad, good, n);
                bad[pos] = (uint8_t)(bad[pos] ^ v);
                tc_decoder_reset(&dec);
                accepted += feed(&dec, bad, n, &cmd, &events) == TC_OK;
                lost += feed(&dec, good, n, &cmd, &events) != TC_OK;
            }
        }
    }
    CHECK(accepted == 0);
    CHECK(lost == 0);

    tc_decoder_reset(&dec);
    feed(&dec, noise, sizeof noise, &cmd, &events); /* trailing 55 may be a header's first byte */
    n = from_hex(SAMPLES[0], good);
    CHECK(feed(&dec, good, n, &cmd, &events) == TC_OK && events == 1);
    CHECK(feed(&dec, good, n, &cmd, &events) == TC_OK && events == 1); /* back to back, no reset */
}

int main(void)
{
    test_encode_samples();
    test_decode_samples();
    test_field_placement();
    test_rejects();
    test_corruption_and_resync();
    printf("%d checks, %d failures\n", checks, failures);
    return failures != 0;
}
