package main

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"math"
	"regexp"
	"strconv"
	"strings"
	"time"
)

const maxFrame = 64 * 1024

type sample struct {
	remoteID string
	observed time.Time
	values   map[string]any
}

// Standard CRC-16/ARC, initial value zero, reflected polynomial 0xA001.
func crc(data []byte) uint16 {
	var sum uint16
	for _, b := range data {
		sum ^= uint16(b)
		for i := 0; i < 8; i++ {
			if sum&1 != 0 {
				sum = (sum >> 1) ^ 0xa001
			} else {
				sum >>= 1
			}
		}
	}
	return sum
}

var obisLine = regexp.MustCompile(`^([0-9]+-[0-9]+:[0-9]+\.[0-9]+\.[0-9]+)\(([^()]*)\)`)
var decimal = regexp.MustCompile(`^[0-9]+(\.[0-9]+)?$`)

// Read P1 stream frame from / to !, verify exactly four hexadecimal CRC
// digits and line ending. Junk and rejected frames never become telemetry.
func readFrame(r *bufio.Reader, endpoint string) (sample, error) {
	for {
		b, err := r.ReadByte()
		if err != nil {
			return sample{}, err
		}
		if b != '/' {
			continue
		}
		frame := []byte{'/'}
		for len(frame) < maxFrame {
			b, err = r.ReadByte()
			if err != nil {
				return sample{}, err
			}
			if b == '/' {
				frame = frame[:1]
				continue
			}
			frame = append(frame, b)
			if b == '!' {
				break
			}
		}
		if frame[len(frame)-1] != '!' {
			return sample{}, errors.New("oversized DSMR telegram")
		}
		var c [4]byte
		if _, err = io.ReadFull(r, c[:]); err != nil {
			return sample{}, err
		}
		b, err = r.ReadByte()
		if err != nil {
			return sample{}, err
		}
		if b == '\r' {
			b, err = r.ReadByte()
			if err != nil {
				return sample{}, err
			}
		}
		if b != '\n' {
			return sample{}, errors.New("invalid DSMR CRC suffix")
		}
		n, err := strconv.ParseUint(string(c[:]), 16, 16)
		if err != nil || len(c) != 4 || uint16(n) != crc(frame) {
			continue
		}
		s, err := parseFrame(frame, endpoint)
		if err == nil {
			return s, nil
		}
		// Invalid mapped contents cannot silently substitute zero or published state.
		// Treat a malformed but CRC-correct frame as a rejected sample.
		return sample{}, err
	}
}

type metric struct {
	code, key, unit string
	multiplier      float64
}

var meters = []metric{
	{"1-0:1.7.0", "power_import_w", "kW", 1000}, {"1-0:2.7.0", "power_export_w", "kW", 1000},
	{"1-0:1.8.0", "energy_import_kwh", "kWh", 1}, {"1-0:2.8.0", "energy_export_kwh", "kWh", 1},
	{"1-0:1.8.1", "energy_import_t1_kwh", "kWh", 1}, {"1-0:1.8.2", "energy_import_t2_kwh", "kWh", 1},
	{"1-0:2.8.1", "energy_export_t1_kwh", "kWh", 1}, {"1-0:2.8.2", "energy_export_t2_kwh", "kWh", 1},
	{"1-0:31.7.0", "current_l1_a", "A", 1}, {"1-0:51.7.0", "current_l2_a", "A", 1}, {"1-0:71.7.0", "current_l3_a", "A", 1},
	{"1-0:32.7.0", "voltage_l1_v", "V", 1}, {"1-0:52.7.0", "voltage_l2_v", "V", 1}, {"1-0:72.7.0", "voltage_l3_v", "V", 1},
	{"1-0:21.7.0", "power_import_l1_w", "kW", 1000}, {"1-0:41.7.0", "power_import_l2_w", "kW", 1000}, {"1-0:61.7.0", "power_import_l3_w", "kW", 1000},
	{"1-0:22.7.0", "power_export_l1_w", "kW", 1000}, {"1-0:42.7.0", "power_export_l2_w", "kW", 1000}, {"1-0:62.7.0", "power_export_l3_w", "kW", 1000},
}

func parseFrame(frame []byte, endpoint string) (sample, error) {
	fields := map[string]string{}
	for _, line := range bytes.Split(frame, []byte{'\n'}) {
		m := obisLine.FindStringSubmatch(strings.TrimSpace(string(line)))
		if len(m) != 3 {
			continue
		}
		if old, exists := fields[m[1]]; exists && old != m[2] {
			return sample{}, errors.New("conflicting duplicate OBIS register")
		}
		fields[m[1]] = m[2]
	}
	out := map[string]any{}
	for _, spec := range meters {
		raw, exists := fields[spec.code]
		if !exists {
			continue
		}
		num, unit, ok := strings.Cut(raw, "*")
		if !ok || unit != spec.unit || !decimal.MatchString(num) {
			return sample{}, fmt.Errorf("invalid value or unit for %s", spec.code)
		}
		n, err := strconv.ParseFloat(num, 64)
		if err != nil || math.IsNaN(n) || math.IsInf(n, 0) || n < 0 || math.IsInf(n*spec.multiplier, 0) {
			return sample{}, fmt.Errorf("invalid numeric register %s", spec.code)
		}
		out[spec.key] = n * spec.multiplier
	}
	if len(out) == 0 {
		return sample{}, errors.New("no recognized electricity registers")
	}
	sumComplete(out, "energy_import_kwh", "energy_import_t1_kwh", "energy_import_t2_kwh")
	sumComplete(out, "energy_export_kwh", "energy_export_t1_kwh", "energy_export_t2_kwh")
	sumComplete(out, "power_import_w", "power_import_l1_w", "power_import_l2_w", "power_import_l3_w")
	sumComplete(out, "power_export_w", "power_export_l1_w", "power_export_l2_w", "power_export_l3_w")
	netPower(out, "power_net_w", "power_import_w", "power_export_w")
	for _, phase := range []string{"l1", "l2", "l3"} {
		netPower(out, "power_net_"+phase+"_w", "power_import_"+phase+"_w", "power_export_"+phase+"_w")
	}
	equipment := fields["0-0:96.1.1"]
	if _, e := hex.DecodeString(equipment); e == nil {
		equipment = strings.ToUpper(equipment)
	}
	identity := "endpoint:" + endpoint
	if equipment != "" {
		identity = "equipment:" + equipment
	}
	sum := sha256.Sum256([]byte(identity))
	return sample{remoteID: "p1-" + hex.EncodeToString(sum[:16]), observed: time.Now().UTC(), values: out}, nil
}

func sumComplete(m map[string]any, dest string, keys ...string) {
	if _, exists := m[dest]; exists {
		return
	}
	var sum float64
	for _, k := range keys {
		n, ok := m[k].(float64)
		if !ok {
			return
		}
		sum += n
	}
	if !math.IsInf(sum, 0) {
		m[dest] = sum
	}
}
func netPower(m map[string]any, dest, in, out string) {
	a, aok := m[in].(float64)
	b, bok := m[out].(float64)
	if aok && bok {
		m[dest] = a - b
	}
}
