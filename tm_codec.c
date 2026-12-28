#include "tm_codec.h"

typedef enum {
    ADC,   /* ADC128D818: 12 bits, left-aligned, value = D * factor */
    HALL,  /* ACS712: D * 0.625 mV around 2500 mV, 185 mV/A */
    TMP112, /* 12-bit two's complement, left-aligned. The spec adds 1 to negative readings; the chip and the firmware do not */
    AFEC_CHIP,  /* AD7298 internal sensor: 12-bit two's complement, right-aligned */
    AFEC_INPUT  /* AD7298 channel 2, right-aligned */
} kind_t;

static const struct {
    uint8_t     kind;
    double      factor;
    const char *unit;
} CHANNEL[TM_CHANNELS] = {
    /* DAP: 5V 3V3 2V5 1V2, their currents, TMP1..4 */
    {ADC, 0.00125, "V"}, {ADC, 0.00125, "V"}, {ADC, 0.000625, "V"}, {ADC, 0.000625, "V"},
    {ADC, 0.3125, "mA"}, {ADC, 0.3125, "mA"}, {ADC, 0.625, "mA"}, {ADC, 0.3125, "mA"},
    {TMP112, 0.0625, "C"}, {TMP112, 0.0625, "C"}, {TMP112, 0.0625, "C"}, {TMP112, 0.0625, "C"},
    /* PSU: 15V 3V3 6V, I 15V, I 3V3, I 6V, 5V, I 5V */
    {ADC, 0.00375, "V"}, {ADC, 0.00125, "V"}, {ADC, 0.001875, "V"}, {ADC, 62500.0 / 260288.0, "mA"},
    {ADC, 3125.0 / 12000.0, "mA"}, {ADC, 62500.0 / 260288.0, "mA"}, {ADC, 0.00125, "V"}, {ADC, 6250.0 / 2366.0, "mA"},
    /* PSU: N15V, N6V, I N15V, I N6V, 12V, N12V, I 12V, I N12V */
    {ADC, -625.0 / 150000.0, "V"}, {ADC, -625.0 / 400000.0, "V"}, {ADC, 0.125, "mA"}, {ADC, 0.125, "mA"},
    {ADC, 0.005, "V"}, {ADC, -0.005, "V"}, {HALL, 0.625, "mA"}, {HALL, 0.625, "mA"},
    /* PSU: I 3V3 Out2, 3V3 Out2, I 3V3 Out1, 3V3 Out1, TMP1..4 */
    {ADC, 3125.0 / 12000.0, "mA"}, {ADC, 0.000625, "V"}, {ADC, 3125.0 / 12000.0, "mA"}, {ADC, 0.000625, "V"},
    {TMP112, 0.0625, "C"}, {TMP112, 0.0625, "C"}, {TMP112, 0.0625, "C"}, {TMP112, 0.0625, "C"},
    /* HVPS TMP2, TMP1: the spec gives only the sensor voltage, no formula to degrees */
    {ADC, 0.000625, "V"}, {ADC, 0.000625, "V"},
    {AFEC_CHIP, 0.25, "C"}, {AFEC_INPUT, 0, "C"},
};

static unsigned frame_size(uint8_t apid)
{
    switch (apid) {
    case TM_TIME_LOG:    return 18;
    case TM_DIGITAL_HK:  return 76;
    case TM_ANALOG_SOH:  return 98;
    case TM_HV_FEEDBACK: return 24;
    default:             return 0;
    }
}

void tm_decoder_start(tm_decoder_t *dec)
{
    dec->frame[0] = 0x55;
    dec->frame[1] = 0xAA;
    dec->frame[2] = TM_TYPE;
    dec->count = 3;
    dec->size = TM_MAX_FRAME;
}

tm_status_t tm_decoder_feed(tm_decoder_t *dec, uint8_t byte)
{
    unsigned i;
    uint8_t  sum = 0;

    dec->frame[dec->count++] = byte;
    if (dec->count == 6) {
        unsigned size = frame_size(byte), len = ((unsigned)dec->frame[3] << 8) | dec->frame[4];
        if (size == 0) return TM_ERR_APID;
        if (len != size - 6 && !(byte == TM_DIGITAL_HK && len == size - 8)) return TM_ERR_LENGTH;
        dec->size = (uint8_t)size;
    }
    if (dec->count < dec->size) return TM_PENDING;
    if (dec->frame[dec->size - 2] != 0xFB || dec->frame[dec->size - 1] != 0xF2) return TM_ERR_TRAILER;
    for (i = 2; i < dec->size - 3u; i++) sum = (uint8_t)(sum + dec->frame[i]);
    return sum == dec->frame[dec->size - 3] ? TM_OK : TM_ERR_CHECKSUM;
}

static int word(const uint8_t *frame, unsigned offset) { return (frame[offset] << 8) | frame[offset + 1]; }

static int signed12(int value) { return value & 0x800 ? value - 0x1000 : value; }

double tm_analog_value(const uint8_t *frame, unsigned channel, const char **unit)
{
    int    raw = word(frame, 14 + 2 * (channel - 1));
    double factor = CHANNEL[channel - 1].factor;

    *unit = CHANNEL[channel - 1].unit;
    switch (CHANNEL[channel - 1].kind) {
    case HALL:       return ((raw >> 4) * factor - 2500.0) / 0.185;
    case TMP112:     return signed12(raw >> 4) * factor;
    case AFEC_CHIP:  return signed12(raw & 0xFFF) * factor;
    case AFEC_INPUT: return -((raw & 0xFFF) * 25.0 / 40960.0 - 1.3) / 0.0082 + 30.0;
    default:         return (raw >> 4) * factor + 0.0; /* + 0.0: no "-0" on the negative supplies */
    }
}

double tm_hv_ref(const uint8_t *frame, unsigned index)
{
    return (word(frame, 14 + 2 * (index - 1)) >> 4) * (index == 1 ? 0.061875 : 0.625);
}
