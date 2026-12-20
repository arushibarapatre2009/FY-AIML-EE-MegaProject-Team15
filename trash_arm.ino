/*
  trash_arm.ino  -  stationary arm with 4 servos (Arduino Uno / Nano)

  Servos: BASE (rotates the arm left/right), SHOULDER, ELBOW, GRIPPER.

  Commands (from the laptop over Bluetooth OR from the USB Serial Monitor, 9600 baud, Newline):
    G90,50,60   grab an item at base=90, shoulder=50, elbow=60, drop it in the bin, reply "DONE"
    P           test pick at the fixed spot straight ahead (uses the DOWN_* angles below)
    H           move the arm to the home pose
    D           take whatever the gripper holds to the bin, release it, go home, reply "DONE"
    M90,100,80,20  smooth move to base,shoulder,elbow,gripper angles, reply "OK" (manual control)

  Calibration commands (set one servo directly, the number is the angle in degrees):
    b90   BASE     s120  SHOULDER     e90  ELBOW     g60  GRIPPER
    q     print the current angles ("ANGLES base shoulder elbow gripper")
*/

#include <Servo.h>
#include <SoftwareSerial.h>

// ============================== PIN MAP ==============================
// HC-05 Bluetooth (SoftwareSerial keeps the USB port free for uploading/debugging)
const int BT_RX = 10;   // Arduino receives here   <- HC-05 TX
const int BT_TX = 11;   // Arduino sends from here -> HC-05 RX (through the voltage divider)

// Servos (the Servo library works on any digital pin)
const int PIN_BASE     = 2;
const int PIN_SHOULDER = 3;
const int PIN_ELBOW    = 4;
const int PIN_GRIP     = 9;

// ===================== ARM CALIBRATION (EDIT THESE) ==================
// Home: arm raised, pointing straight ahead, gripper open.
const int HOME_BASE     = 90;
const int HOME_SHOULDER = 130;
const int HOME_ELBOW    = 90;

// Fixed test spot straight ahead, used only by the P command.
const int DOWN_SHOULDER = 50;
const int DOWN_ELBOW    = 60;

// Over the bin.
const int BIN_BASE      = 170;
const int BIN_SHOULDER  = 110;
const int BIN_ELBOW     = 90;

const int GRIP_OPEN     = 20;
const int GRIP_CLOSED   = 95;

const int STEP_DELAY    = 15;    // ms per degree of arm movement (bigger = slower and gentler)
const int MANUAL_STEP_DELAY = 8; // ms per degree for the M command (manual control from the phone)
const int SAFE_MIN      = 10;    // G command angles outside this range are refused
const int SAFE_MAX      = 170;

// ================================ CODE ===============================
SoftwareSerial bt(BT_RX, BT_TX);
Servo servos[4];                                  // 0 base, 1 shoulder, 2 elbow, 3 gripper
const int servoPins[4] = {PIN_BASE, PIN_SHOULDER, PIN_ELBOW, PIN_GRIP};
int cur[4];                                       // current servo angles

void say(const char *msg) {
  Serial.println(msg);
  bt.println(msg);
}

// Move all four servos to the target angles, one degree at a time (smooth, low current spikes).
void moveToSpeed(int tb, int ts, int te, int tg, int stepMs) {
  int target[4] = {tb, ts, te, tg};
  bool anyMoved = true;
  while (anyMoved) {
    anyMoved = false;
    for (int i = 0; i < 4; i++) {
      if (cur[i] < target[i])      { cur[i]++; anyMoved = true; }
      else if (cur[i] > target[i]) { cur[i]--; anyMoved = true; }
      servos[i].write(cur[i]);
    }
    delay(stepMs);
  }
}

void moveTo(int tb, int ts, int te, int tg) {
  moveToSpeed(tb, ts, te, tg, STEP_DELAY);
}

void homePose() {
  moveTo(HOME_BASE, HOME_SHOULDER, HOME_ELBOW, GRIP_OPEN);
}

// Pick an item at the given arm angles, drop it in the bin, return home.
void grabAt(int b, int s, int e) {
  homePose();                                                // start from home, gripper open
  moveTo(b, HOME_SHOULDER, HOME_ELBOW, GRIP_OPEN);           // turn toward the item (arm raised)
  moveTo(b, s, e, GRIP_OPEN);                                // reach down to it
  delay(300);
  moveTo(b, s, e, GRIP_CLOSED);                              // close the gripper
  delay(400);
  moveTo(b, HOME_SHOULDER, HOME_ELBOW, GRIP_CLOSED);         // lift
  moveTo(BIN_BASE, BIN_SHOULDER, BIN_ELBOW, GRIP_CLOSED);    // swing over the bin
  delay(200);
  moveTo(BIN_BASE, BIN_SHOULDER, BIN_ELBOW, GRIP_OPEN);      // release
  delay(500);
  homePose();                                                // back to start
  say("DONE");
}

// Carry whatever is in the gripper to the bin, release it and go home.
void dropInBin() {
  moveTo(cur[0], HOME_SHOULDER, HOME_ELBOW, cur[3]);          // lift first
  moveTo(BIN_BASE, BIN_SHOULDER, BIN_ELBOW, cur[3]);          // swing over the bin
  delay(200);
  moveTo(BIN_BASE, BIN_SHOULDER, BIN_ELBOW, GRIP_OPEN);       // release
  delay(500);
  homePose();
  say("DONE");
}

void setAngle(int index, int value) {
  if (value < 1) return;                        // parseInt returns 0 when no number arrived
  cur[index] = constrain(value, 0, 180);
  servos[index].write(cur[index]);
}

void printStatus() {
  char buf[48];
  snprintf(buf, sizeof(buf), "ANGLES %d %d %d %d", cur[0], cur[1], cur[2], cur[3]);
  say(buf);
}

void flushInput() {
  while (Serial.available()) Serial.read();
  while (bt.available()) bt.read();
}

bool safe(int v) {
  return v >= SAFE_MIN && v <= SAFE_MAX;
}

void handle(char c, Stream &s) {
  switch (c) {
    case 'G': {
      int b  = s.parseInt();
      int sh = s.parseInt();
      int el = s.parseInt();
      if (safe(b) && safe(sh) && safe(el)) {
        grabAt(b, sh, el);
        flushInput();
      } else {
        say("ERR");
      }
      break;
    }
    case 'P': grabAt(HOME_BASE, DOWN_SHOULDER, DOWN_ELBOW); flushInput(); break;
    case 'H': homePose(); say("HOME"); break;
    case 'D': dropInBin(); flushInput(); break;
    case 'M': {
      int b  = s.parseInt();
      int sh = s.parseInt();
      int el = s.parseInt();
      int gr = s.parseInt();
      if (safe(b) && safe(sh) && safe(el) && gr >= 1 && gr <= 180) {
        moveToSpeed(b, sh, el, gr, MANUAL_STEP_DELAY);
        say("OK");
      } else {
        say("ERR");
      }
      break;
    }

    case 'b': setAngle(0, s.parseInt()); break;
    case 's': setAngle(1, s.parseInt()); break;
    case 'e': setAngle(2, s.parseInt()); break;
    case 'g': setAngle(3, s.parseInt()); break;
    case 'q': printStatus(); break;
    default: break;   // ignores newlines and unknown characters
  }
}

void setup() {
  Serial.begin(9600);
  bt.begin(9600);
  Serial.setTimeout(100);
  bt.setTimeout(100);

  cur[0] = HOME_BASE; cur[1] = HOME_SHOULDER; cur[2] = HOME_ELBOW; cur[3] = GRIP_OPEN;
  for (int i = 0; i < 4; i++) {
    servos[i].attach(servoPins[i]);
    servos[i].write(cur[i]);
  }
  say("READY");
}

void loop() {
  while (Serial.available()) handle(Serial.read(), Serial);
  while (bt.available())     handle(bt.read(), bt);
}
