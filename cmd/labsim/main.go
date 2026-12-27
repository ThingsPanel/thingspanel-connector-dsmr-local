// Offline/isolated lab fixture only. Synthetic meter identities and values.
package main

import (
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"

	"github.com/gorilla/websocket"
)

const tcpPort = ":1502"
const wsPort = ":8080"

type scenario struct {
	TCP string `json:"tcp"`
	WS  string `json:"ws"`
}

func readScenario(path string) (scenario, error) {
	f, e := os.Open(path)
	if e != nil {
		return scenario{}, e
	}
	defer f.Close()
	dec := json.NewDecoder(io.LimitReader(f, 4096))
	dec.DisallowUnknownFields()
	var s scenario
	if e = dec.Decode(&s); e != nil {
		return s, e
	}
	if e = dec.Decode(new(any)); e != io.EOF {
		return s, fmt.Errorf("trailing state data")
	}
	for _, v := range []string{s.TCP, s.WS} {
		if v != "baseline" && v != "failure" && v != "recovery" {
			return s, fmt.Errorf("invalid phase")
		}
	}
	return s, nil
}
func crc(data []byte) uint16 {
	var sum uint16
	for _, v := range data {
		sum ^= uint16(v)
		for i := 0; i < 8; i++ {
			if sum&1 == 1 {
				sum = (sum >> 1) ^ 0xa001
			} else {
				sum >>= 1
			}
		}
	}
	return sum
}
func telegram(transport, phase string) string {
	// Distinct meter ID plus different readings demonstrate no cross-device routing.
	id := "54503831392D503031302D544350" // TP819-P010-TCP
	imp, exp, energy1, energy2, current, voltage := "01.250", "00.000", "001.000", "002.500", "005", "230.0"
	if transport == "ws" {
		id = "54503831392D503031302D5753" // TP819-P010-WS
		imp, exp, energy1, energy2, current, voltage = "00.125", "00.250", "003.000", "004.250", "000", "231.0"
	}
	if phase == "recovery" && transport == "tcp" {
		imp, exp, energy1, energy2, current, voltage = "00.500", "00.100", "001.250", "002.500", "002", "232.0"
	}
	if phase == "recovery" && transport == "ws" {
		imp, exp, energy1, energy2, current, voltage = "00.050", "00.400", "003.250", "004.500", "000", "233.0"
	}
	rows := []string{"/TP8195DSMR", "", fmt.Sprintf("0-0:96.1.1(%s)", id), fmt.Sprintf("1-0:1.7.0(%s*kW)", imp), fmt.Sprintf("1-0:2.7.0(%s*kW)", exp), fmt.Sprintf("1-0:1.8.1(%s*kWh)", energy1), fmt.Sprintf("1-0:1.8.2(%s*kWh)", energy2), fmt.Sprintf("1-0:31.7.0(%s*A)", current), fmt.Sprintf("1-0:32.7.0(%s*V)", voltage), "!"}
	raw := strings.Join(rows, "\r\n")
	return fmt.Sprintf("%s%04X\r\n", raw, crc([]byte(raw)))
}

type fixture struct {
	path  string
	mu    sync.Mutex
	count map[string]int
}

func (f *fixture) phase(name string) string {
	s, e := readScenario(f.path)
	if e != nil {
		return "failure"
	}
	if name == "tcp" {
		return s.TCP
	}
	return s.WS
}
func (f *fixture) mark(name, phase string) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.count[name]++
	log.Printf("p010_fixture transport=%s phase=%s samples=%d", name, phase, f.count[name])
}
func (f *fixture) tcp(l net.Listener) {
	for {
		c, e := l.Accept()
		if e != nil {
			return
		}
		go func(c net.Conn) {
			defer c.Close()
			phase := f.phase("tcp")
			f.mark("tcp", phase)
			if phase == "failure" {
				return
			}
			b := telegram("tcp", phase)
			_ = c.SetWriteDeadline(time.Now().Add(3 * time.Second))
			if _, e := io.WriteString(c, b[:19]); e != nil {
				return
			}
			_, _ = io.WriteString(c, b[19:])
		}(c)
	}
}
func (f *fixture) ws(w http.ResponseWriter, r *http.Request) {
	if r.URL.Path != "/ws" {
		http.NotFound(w, r)
		return
	}
	u := websocket.Upgrader{}
	c, e := u.Upgrade(w, r, nil)
	if e != nil {
		return
	}
	defer c.Close()
	phase := f.phase("ws")
	f.mark("ws", phase)
	if phase == "failure" {
		return
	}
	b := telegram("ws", phase)
	_ = c.SetWriteDeadline(time.Now().Add(3 * time.Second))
	if e = c.WriteMessage(websocket.TextMessage, []byte(b[:31])); e != nil {
		return
	}
	_ = c.WriteMessage(websocket.BinaryMessage, []byte(b[31:]))
}
func main() {
	path := os.Getenv("P010_LAB_STATE")
	if path == "" {
		log.Fatal("P010_LAB_STATE is required")
	}
	if _, e := readScenario(path); e != nil {
		log.Fatal("P010 fixture state invalid")
	}
	f := &fixture{path: path, count: map[string]int{}}
	l, e := net.Listen("tcp", tcpPort)
	if e != nil {
		log.Fatal(e)
	}
	defer l.Close()
	go f.tcp(l)
	m := http.NewServeMux()
	m.HandleFunc("/ws", f.ws)
	m.HandleFunc("/health", func(w http.ResponseWriter, _ *http.Request) { w.Write([]byte("ok")) })
	srv := http.Server{Addr: wsPort, Handler: m, ReadHeaderTimeout: 3 * time.Second}
	log.Fatal(srv.ListenAndServe())
}
