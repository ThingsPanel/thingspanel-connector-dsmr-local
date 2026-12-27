package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestFixtureValues(t *testing.T) {
	tests := []struct{ trans, phase, imp, exp string }{{"tcp", "baseline", "01.250", "00.000"}, {"ws", "baseline", "00.125", "00.250"}, {"tcp", "recovery", "00.500", "00.100"}, {"ws", "recovery", "00.050", "00.400"}}
	for _, tt := range tests {
		s := telegram(tt.trans, tt.phase)
		if !strings.Contains(s, "1-0:1.7.0("+tt.imp+"*kW)") || !strings.Contains(s, "1-0:2.7.0("+tt.exp+"*kW)") {
			t.Fatal(tt)
		}
		if !strings.HasSuffix(s, "\r\n") || strings.LastIndex(s, "!") != len(s)-7 {
			t.Fatal("suffix")
		}
	}
	if crc([]byte("123456789")) != 0xbb3d {
		t.Fatal("bad CRC")
	}
	p := filepath.Join(t.TempDir(), "state.json")
	_ = os.WriteFile(p, []byte(`{"tcp":"baseline","ws":"failure"}`), 0600)
	if s, e := readScenario(p); e != nil || s.WS != "failure" {
		t.Fatal(s, e)
	}
	_ = os.WriteFile(p, []byte(`{"tcp":"baseline","ws":"bad"}`), 0600)
	if _, e := readScenario(p); e == nil {
		t.Fatal("bad phase accepted")
	}
}
