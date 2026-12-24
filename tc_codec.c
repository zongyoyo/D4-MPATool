#include "tc_codec.h"

#include <string.h>

enum { HEADER_0 = 0x55, HEADER_1 = 0xAA, TYPE_TC = 0x11, TRAILER_0 = 0xFB, TRAILER_1 = 0xF2 };
enum { LEN_OVERHEAD = 3, FRAME_OVERHEAD = 9 }; /* Len counts itself (2) + ApID (1) */

typedef struct {
    uint8_t payload_len;
    uint8_t fixed_arg; /* 0 = none; no fixed code is 0 */
} layout_t;

/* indexed by ApID - TC_CLK */
static const layout_t LAYOUT[] = {
    [TC_CLK - TC_CLK]          = {1, 0x10},
    [TC_STANDBY - TC_CLK]      = {1, 0x4D},
    [TC_WORKING - TC_CLK]      = {1, 0xD4},
    [TC_ADC_SET - TC_CLK]      = {7, 0},
    [TC_CLEAR_FAULTS - TC_CLK] = {1, 0xCF},
    [TC_HK - TC_CLK]           = {1, 0},
    [TC_SW - TC_CLK]           = {1, 0},
    [TC_ATTEN_IN - TC_CLK]     = {1, 0x66},
    [TC_ATTEN_OUT - TC_CLK]    = {1, 0x55},
    [TC_HV_SET - TC_CLK]       = {83, 0},
    [TC_CMD_SAD - TC_CLK]      = {37, 0},
    [TC_SEL_OBC - TC_CLK]      = {1, 0},
    [TC_DEB - TC_CLK]          = {1, 0},
    [TC_SSD_HV_SET - TC_CLK]   = {3, 0},
};

static const layout_t *layout_of(uint8_t apid)
{
    if (apid < TC_CLK || apid > TC_SSD_HV_SET) return NULL;
    return &LAYOUT[apid - TC_CLK];
}

static uint8_t *put_be(uint8_t *p, uint64_t value, unsigned size)
{
    while (size-- > 0) *p++ = (uint8_t)(value >> (8u * size));
    return p;
}

static uint64_t get_be(const uint8_t **p, unsigned size)
{
    uint64_t value = 0;
    while (size-- > 0) value = (value << 8) | *(*p)++;
    return value;
}

/* one range check for both directions */
static int args_valid(const tc_command_t *cmd)
{
    unsigned i;

    switch (cmd->apid) {
    case TC_SW:
        return cmd->u.arg == 0x00 || cmd->u.arg == 0x01 || cmd->u.arg == 0xFF;
    case TC_SEL_OBC:
        return cmd->u.arg == 0xCA || cmd->u.arg == 0xCB;
    case TC_DEB:
        switch (cmd->u.arg) {
        case 0x00: case 0x11: case 0x22: case 0x33: case 0x44: case 0x55: case 0x66:
        case 0xAA: case 0xBB: case 0xCC: case 0xDD: case 0xEE: case 0xFF:
            return 1;
        default:
            return 0;
        }
    case TC_ADC_SET:
        return cmd->u.adc_set.mask <= TC_ADC_ALL;
    case TC_HV_SET:
        for (i = 0; i < TC_HV_SETS; i++) {
            if (cmd->u.hv_set.set[i].top_v > TC_HV_MAX_V || cmd->u.hv_set.set[i].bottom_v > TC_HV_MAX_V) return 0;
        }
        return 1;
    case TC_SSD_HV_SET:
        return cmd->u.ssd_hv_set.voltage_v >= TC_SSD_HV_MIN_V && cmd->u.ssd_hv_set.voltage_v <= TC_SSD_HV_MAX_V;
    default:
        return 1;
    }
}

static void write_payload(const tc_command_t *cmd, uint8_t fixed_arg, uint8_t *p)
{
    unsigned i;

    switch (cmd->apid) {
    case TC_ADC_SET:
        *p++ = cmd->u.adc_set.detection_times;
        p = put_be(p, cmd->u.adc_set.mask, 5); /* channels 33-40 first, 1-8 last; matches soh_item_is_masked() in flight tm.c */
        *p = cmd->u.adc_set.sequence;
        break;
    case TC_HV_SET:
        *p++ = cmd->u.hv_set.duration_s;
        p = put_be(p, cmd->u.hv_set.times, 2);
        for (i = 0; i < TC_HV_SETS; i++) {
            p = put_be(p, cmd->u.hv_set.set[i].top_v, 2);
            p = put_be(p, cmd->u.hv_set.set[i].bottom_v, 2);
        }
        break;
    case TC_CMD_SAD:
        p = put_be(p, cmd->u.sad.year, 2);
        p = put_be(p, cmd->u.sad.day, 2);
        *p++ = cmd->u.sad.hour;
        *p++ = cmd->u.sad.minute;
        *p++ = cmd->u.sad.second;
        *p++ = cmd->u.sad.subsecond;
        for (i = 0; i < 3; i++) p = put_be(p, (uint32_t)cmd->u.sad.position_m[i], 4);
        for (i = 0; i < 4; i++) {
            uint32_t bits;
            memcpy(&bits, &cmd->u.sad.q[i], sizeof bits);
            p = put_be(p, bits, 4);
        }
        *p = cmd->u.sad.sequence;
        break;
    case TC_SSD_HV_SET:
        *p++ = cmd->u.ssd_hv_set.duration_s;
        *p++ = cmd->u.ssd_hv_set.voltage_v;
        *p = cmd->u.ssd_hv_set.sequence;
        break;
    default:
        *p = fixed_arg != 0 ? fixed_arg : cmd->u.arg;
        break;
    }
}

static void read_payload(tc_command_t *cmd, const uint8_t *p)
{
    unsigned i;

    switch (cmd->apid) {
    case TC_ADC_SET:
        cmd->u.adc_set.detection_times = *p++;
        cmd->u.adc_set.mask = get_be(&p, 5);
        cmd->u.adc_set.sequence = *p;
        break;
    case TC_HV_SET:
        cmd->u.hv_set.duration_s = *p++;
        cmd->u.hv_set.times = (uint16_t)get_be(&p, 2);
        for (i = 0; i < TC_HV_SETS; i++) {
            cmd->u.hv_set.set[i].top_v = (uint16_t)get_be(&p, 2);
            cmd->u.hv_set.set[i].bottom_v = (uint16_t)get_be(&p, 2);
        }
        break;
    case TC_CMD_SAD:
        cmd->u.sad.year = (uint16_t)get_be(&p, 2);
        cmd->u.sad.day = (uint16_t)get_be(&p, 2);
        cmd->u.sad.hour = *p++;
        cmd->u.sad.minute = *p++;
        cmd->u.sad.second = *p++;
        cmd->u.sad.subsecond = *p++;
        for (i = 0; i < 3; i++) {
            uint32_t bits = (uint32_t)get_be(&p, 4);
            memcpy(&cmd->u.sad.position_m[i], &bits, sizeof bits);
        }
        for (i = 0; i < 4; i++) {
            uint32_t bits = (uint32_t)get_be(&p, 4);
            memcpy(&cmd->u.sad.q[i], &bits, sizeof bits);
        }
        cmd->u.sad.sequence = *p;
        break;
    case TC_SSD_HV_SET:
        cmd->u.ssd_hv_set.duration_s = *p++;
        cmd->u.ssd_hv_set.voltage_v = *p++;
        cmd->u.ssd_hv_set.sequence = *p;
        break;
    default:
        cmd->u.arg = *p;
        break;
    }
}

size_t tc_encode(const tc_command_t *cmd, uint8_t *out, size_t capacity)
{
    const layout_t *layout = layout_of(cmd->apid);
    size_t frame_len, i;
    uint8_t sum = 0;

    if (layout == NULL || !args_valid(cmd)) return 0;
    frame_len = (size_t)layout->payload_len + FRAME_OVERHEAD;
    if (capacity < frame_len) return 0;

    out[0] = HEADER_0;
    out[1] = HEADER_1;
    out[2] = TYPE_TC;
    put_be(&out[3], (uint64_t)layout->payload_len + LEN_OVERHEAD, 2);
    out[5] = cmd->apid;
    write_payload(cmd, layout->fixed_arg, &out[6]);
    for (i = 2; i < frame_len - 3; i++) sum = (uint8_t)(sum + out[i]);
    out[frame_len - 3] = sum;
    out[frame_len - 2] = TRAILER_0;
    out[frame_len - 1] = TRAILER_1;
    return frame_len;
}

enum { S_HEADER_0, S_HEADER_1, S_TYPE, S_LEN_MSB, S_LEN_LSB, S_APID, S_PAYLOAD, S_CHECKSUM, S_TRAILER_0, S_TRAILER_1 };

void tc_decoder_reset(tc_decoder_t *dec)
{
    memset(dec, 0, sizeof *dec);
}

int tc_decoder_busy(const tc_decoder_t *dec)
{
    return dec->state != S_HEADER_0;
}

/* the offending byte may itself start the next frame */
static tc_status_t reject(tc_decoder_t *dec, uint8_t byte, tc_status_t error)
{
    dec->state = byte == HEADER_0 ? S_HEADER_1 : S_HEADER_0;
    return error;
}

static tc_status_t finish(tc_decoder_t *dec, tc_command_t *cmd)
{
    const layout_t *layout = layout_of(dec->apid);
    tc_command_t decoded;

    dec->state = S_HEADER_0;
    memset(&decoded, 0, sizeof decoded);
    decoded.apid = dec->apid;
    read_payload(&decoded, dec->payload);
    if (layout->fixed_arg != 0 && decoded.u.arg != layout->fixed_arg) return TC_ERR_ARG;
    if (!args_valid(&decoded)) return TC_ERR_ARG;
    *cmd = decoded;
    return TC_OK;
}

tc_status_t tc_decoder_feed(tc_decoder_t *dec, uint8_t byte, tc_command_t *cmd)
{
    const layout_t *layout;

    switch (dec->state) {
    case S_HEADER_0:
        if (byte == HEADER_0) dec->state = S_HEADER_1; /* anything else = line noise, not a frame */
        return TC_PENDING;
    case S_HEADER_1:
        if (byte == HEADER_0) return TC_PENDING; /* 55 55 AA: second 55 is the real header */
        if (byte != HEADER_1) return reject(dec, byte, TC_ERR_HEADER);
        dec->sum = 0;
        dec->index = 0;
        dec->state = S_TYPE;
        return TC_PENDING;
    case S_TYPE:
        if (byte != TYPE_TC) return reject(dec, byte, TC_ERR_TYPE);
        dec->state = S_LEN_MSB;
        break;
    case S_LEN_MSB:
        if (byte != 0) return reject(dec, byte, TC_ERR_LENGTH);
        dec->state = S_LEN_LSB;
        break;
    case S_LEN_LSB:
        dec->len = byte;
        dec->state = S_APID;
        break;
    case S_APID:
        layout = layout_of(byte);
        if (layout == NULL) return reject(dec, byte, TC_ERR_TYPE);
        if (dec->len != layout->payload_len + LEN_OVERHEAD) return reject(dec, byte, TC_ERR_LENGTH);
        dec->apid = byte;
        dec->state = S_PAYLOAD;
        break;
    case S_PAYLOAD:
        dec->payload[dec->index++] = byte;
        if (dec->index == dec->len - LEN_OVERHEAD) dec->state = S_CHECKSUM;
        break;
    case S_CHECKSUM:
        if (byte != dec->sum) return reject(dec, byte, TC_ERR_CHECKSUM);
        dec->state = S_TRAILER_0;
        return TC_PENDING;
    case S_TRAILER_0:
        if (byte != TRAILER_0) return reject(dec, byte, TC_ERR_TRAILER);
        dec->state = S_TRAILER_1;
        return TC_PENDING;
    default: /* S_TRAILER_1 */
        if (byte != TRAILER_1) return reject(dec, byte, TC_ERR_TRAILER);
        return finish(dec, cmd);
    }
    dec->sum = (uint8_t)(dec->sum + byte); /* Type .. last payload byte */
    return TC_PENDING;
}
