/* FS8C MPA telemetry (TM) decoder, spec FS8C_TM v2.5.3, field order checked against the flight firmware.
 *
 * Frame: 55 AA | 22 | Len(2) | ApID | data | checksum | FB F2
 *   checksum = low 8 bits of sum(Type .. last data byte), multi-byte fields big-endian
 *   size is fixed per ApID. Len = size - 6, but the firmware sends 0x44 instead of 0x46 in Digital_HK: both are accepted there.
 */
#ifndef TM_CODEC_H
#define TM_CODEC_H

#include <stdint.h>

#define TM_TYPE      0x22u
#define TM_MAX_FRAME 98u
#define TM_CHANNELS  40u

typedef enum { TM_TIME_LOG = 0x20, TM_DIGITAL_HK = 0x21, TM_ANALOG_SOH = 0x22, TM_HV_FEEDBACK = 0x23 } tm_apid_t;

typedef enum { TM_PENDING = 0, TM_OK, TM_ERR_APID, TM_ERR_LENGTH, TM_ERR_CHECKSUM, TM_ERR_TRAILER } tm_status_t;

typedef struct {
    uint8_t frame[TM_MAX_FRAME]; /* whole frame from header to trailer, valid after TM_OK until the next start */
    uint8_t count, size;
} tm_decoder_t;

/* Call after 55 AA 22 has been seen; then feed the bytes that follow until the status is not TM_PENDING. */
void        tm_decoder_start(tm_decoder_t *dec);
tm_status_t tm_decoder_feed(tm_decoder_t *dec, uint8_t byte);

/* Analog_SoH: physical value of channel 1..TM_CHANNELS (1 = DAP 5V, 40 = AFEC TMP2). *unit = "V", "mA" or "C". */
double tm_analog_value(const uint8_t *frame, unsigned channel, const char **unit);

/* HV_Feedback: HV1..HV3 Ref in V, index 1..3. */
double tm_hv_ref(const uint8_t *frame, unsigned index);

#endif
