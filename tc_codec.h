/* FS8C MPA telecommand (TC) encoder + decoder, spec FS8C_TC v2.5.1.
 *
 * Frame: 55 AA | 11 | Len(2) | ApID | payload | checksum | FB F2
 *   Len      = bytes from Len MSB to last payload byte = payload + 3
 *   checksum = low 8 bits of sum(Type .. last payload byte)
 *   multi-byte fields big-endian
 *
 * Plain C99, no heap, no OS: same source for PC and Cortex-M3.
 */
#ifndef TC_CODEC_H
#define TC_CODEC_H

#include <stddef.h>
#include <stdint.h>

#define TC_MAX_PAYLOAD 83u                   /* HV_SET */
#define TC_MAX_FRAME   (TC_MAX_PAYLOAD + 9u) /* + header 2, type 1, len 2, apid 1, checksum 1, trailer 2 */

#define TC_HV_SETS      20u
#define TC_HV_MAX_V     2000u
#define TC_SSD_HV_MIN_V 30u /* limits from flight parser.c; spec sheet gives none */
#define TC_SSD_HV_MAX_V 80u

/* ADC mask bit for channel n = 1..40, Analog_SoH order (1 = DAP 5V, 40 = AFEC TMP2). Bit set = channel masked. */
#define TC_ADC_CHANNEL(n) (UINT64_C(1) << ((n) - 1))
#define TC_ADC_ALL        ((UINT64_C(1) << 40) - 1)

typedef enum {
    TC_CLK          = 0x10,
    TC_STANDBY      = 0x11,
    TC_WORKING      = 0x12,
    TC_ADC_SET      = 0x13,
    TC_CLEAR_FAULTS = 0x14,
    TC_HK           = 0x15,
    TC_SW           = 0x16,
    TC_ATTEN_IN     = 0x17,
    TC_ATTEN_OUT    = 0x18,
    TC_HV_SET       = 0x19,
    TC_CMD_SAD      = 0x1A,
    TC_SEL_OBC      = 0x1B,
    TC_DEB          = 0x1C,
    TC_SSD_HV_SET   = 0x1D
} tc_apid_t;

typedef struct {
    uint8_t apid; /* tc_apid_t, selects the union member */
    union {
        /* HK: period in 0.1 s, 0 = stop. SW: 00 stop / 01 real / FF test. SEL_OBC: CA = A / CB = B. DEB: spec code list.
         * CLK, STANDBY, WORKING, CLEAR_FAULTS, ATTEN_IN, ATTEN_OUT carry a fixed code: encoder ignores arg and fills it in. */
        uint8_t arg;

        struct {
            uint8_t  detection_times; /* how many times the mask applies, 0 = until changed */
            uint64_t mask;            /* OR of TC_ADC_CHANNEL(n) */
            uint8_t  sequence;
        } adc_set;

        struct {
            uint8_t  duration_s; /* 0 = stop, 255 = continuous */
            uint16_t times;
            struct {
                uint16_t top_v, bottom_v; /* 0..TC_HV_MAX_V */
            } set[TC_HV_SETS];
        } hv_set;

        struct {
            uint16_t year, day; /* day of year, 1 Jan = 1 */
            uint8_t  hour, minute, second, subsecond;
            int32_t  position_m[3]; /* ECI X, Y, Z */
            float    q[4];          /* ECI -> S/C body, q1..q4, IEEE-754 */
            uint8_t  sequence;
        } sad;

        struct {
            uint8_t duration_s; /* 0 = stop, 255 = continuous */
            uint8_t voltage_v;  /* TC_SSD_HV_MIN_V..TC_SSD_HV_MAX_V, also when duration_s = 0 */
            uint8_t sequence;
        } ssd_hv_set;
    } u;
} tc_command_t;

/* Errors map 1:1 to the Digital_HK "N commands with bad ..." counters. */
typedef enum {
    TC_PENDING = 0,
    TC_OK,           /* *cmd is valid */
    TC_ERR_HEADER,   /* 55 not followed by AA */
    TC_ERR_TYPE,     /* Type not 0x11, or unknown ApID */
    TC_ERR_LENGTH,   /* Len does not match ApID */
    TC_ERR_CHECKSUM,
    TC_ERR_TRAILER,
    TC_ERR_ARG       /* frame intact, value out of range */
} tc_status_t;

typedef struct {
    uint8_t state, len, apid, index, sum;
    uint8_t payload[TC_MAX_PAYLOAD];
} tc_decoder_t;

/* Encode cmd into out. Returns frame length; 0 if ApID unknown, value out of range, or capacity too small (out untouched). */
size_t tc_encode(const tc_command_t *cmd, uint8_t *out, size_t capacity);

/* Call before first use, and on receive timeout to drop a partial frame. */
void tc_decoder_reset(tc_decoder_t *dec);

/* Nonzero while a frame is partly received: run the receive timeout only then. */
int tc_decoder_busy(const tc_decoder_t *dec);

/* Feed one received byte. cmd is written only on TC_OK. After TC_OK or an error the decoder hunts for the next header by itself. */
tc_status_t tc_decoder_feed(tc_decoder_t *dec, uint8_t byte, tc_command_t *cmd);

#endif
