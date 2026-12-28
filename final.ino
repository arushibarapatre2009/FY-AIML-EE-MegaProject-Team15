
#include <Servo.h>
#include <EEPROM.h>

// ==========================================
// 1. PIN CONFIGURATION
// ==========================================
const int PIN_BASE     = 9;
const int PIN_SHOULDER = 6;
const int PIN_ELBOW    = 5;
const int PIN_GRIPPER  = 3;

// ==========================================
// 2. CALIBRATION & SAFETY LIMITS
// Adjust these after testing your arm
// ==========================================
const int LIMIT_MIN[4] = { 10,  10,  10,  10 };  // Safe min angles {Base, Shoulder, Elbow, Gripper}
const int LIMIT_MAX[4] = { 170, 170, 170, 170 }; // Safe max angles

// Home Pose (arm raised, pointing forward, gripper open)
int HOME_BASE     = 90;
int HOME_SHOULDER = 120;
int HOME_ELBOW    = 90;
int GRIP_OPEN     = 20;
int GRIP_CLOSED   = 95;

// Bin Pose (arm rotated over your collection bin)
int BIN_BASE      = 165;
int BIN_SHOULDER  = 110;
int BIN_ELBOW     = 90;

// Movement settings (gentle defaults for SG90 plastic gears)
int stepSize  = 5;   // Degrees per nudge (a/d, w/s, i/k)
int stepDelay = 20;  // Milliseconds per degree (higher = slower & smoother)

// ==========================================
// 3. INTERNAL STATE & EEPROM STORAGE
// ==========================================
Servo servos[4];
int curPos[4] = { HOME_BASE, HOME_SHOULDER, HOME_ELBOW, GRIP_OPEN };

const int MAX_SLOTS = 8;
const byte EEPROM_MAGIC = 0xA5;

// Clamp angle to safe limits for joint idx (0=Base, 1=Shoulder, 2=Elbow, 3=Gripper)
int clampAngle(int idx, int angle) {
  if (angle < LIMIT_MIN[idx]) return LIMIT_MIN[idx];
  if (angle > LIMIT_MAX[idx]) return LIMIT_MAX[idx];
  return angle;
}

// Smoothly move all 4 servos simultaneously to target angles
void moveSmooth(int t0, int t1, int t2, int t3) {
  int target[4] = {
    clampAngle(0, t0),
    clampAngle(1, t1),
    clampAngle(2, t2),
    clampAngle(3, t3)
  };

  bool moving = true;
  while (moving) {
    moving = false;
    for (int i = 0; i < 4; i++) {
      if (curPos[i] < target[i]) {
        curPos[i]++;
        servos[i].write(curPos[i]);
        moving = true;
      } else if (curPos[i] > target[i]) {
        curPos[i]--;
        servos[i].write(curPos[i]);
        moving = true;
      }
    }
    if (moving) delay(stepDelay);
  }
}

void printAngles() {
  Serial.print(F("POS -> Base:"));
  Serial.print(curPos[0]);
  Serial.print(F(" Shoulder:"));
  Serial.print(curPos[1]);
  Serial.print(F(" Elbow:"));
  Serial.print(curPos[2]);
  Serial.print(F(" Gripper:"));
  Serial.print(curPos[3]);
  Serial.print(F(" | Step:"));
  Serial.print(stepSize);
  Serial.print(F(" Delay:"));
  Serial.print(stepDelay);
  Serial.println(F("ms"));
}

void printHelp() {
  Serial.println(F("=== MANUAL ARM COMMANDS ==="));
  Serial.println(F("a / d          : Base - / + (add number to repeat, e.g. d3)"));
  Serial.println(F("w / s          : Shoulder + / - (e.g. w2)"));
  Serial.println(F("i / k          : Elbow + / - (e.g. k4)"));
  Serial.println(F("o / c          : Open / Close gripper"));
  Serial.println(F("b=90 s=120 ... : Set exact angle (b, s, e, g)"));
  Serial.println(F("M90,100,80,20  : Move all 4 (Base,Shoulder,Elbow,Gripper)"));
  Serial.println(F("H / U / B      : Home / Lift Up / Swing to Bin"));
  Serial.println(F("x1..x8         : Save current pose to slot 1-8"));
  Serial.println(F("r1..r8 / l     : Recall pose 1-8 / List saved poses"));
  Serial.println(F("t=5 / v=20     : Set step size (deg) / speed delay (ms)"));
  Serial.println(F("q / ?          : Show current angles / Help"));
}

void savePose(int slot) {
  if (slot < 1 || slot > MAX_SLOTS) {
    Serial.println(F("ERR: Slot must be 1-8"));
    return;
  }
  int addr = (slot - 1) * 5;
  EEPROM.update(addr, EEPROM_MAGIC);
  for (int i = 0; i < 4; i++) {
    EEPROM.update(addr + 1 + i, (byte)curPos[i]);
  }
  Serial.print(F("Saved pose to slot "));
  Serial.println(slot);
}

void recallPose(int slot) {
  if (slot < 1 || slot > MAX_SLOTS) {
    Serial.println(F("ERR: Slot must be 1-8"));
    return;
  }
  int addr = (slot - 1) * 5;
  if (EEPROM.read(addr) != EEPROM_MAGIC) {
    Serial.print(F("ERR: Slot "));
    Serial.print(slot);
    Serial.println(F(" is empty"));
    return;
  }
  int p0 = EEPROM.read(addr + 1);
  int p1 = EEPROM.read(addr + 2);
  int p2 = EEPROM.read(addr + 3);
  int p3 = EEPROM.read(addr + 4);
  moveSmooth(p0, p1, p2, p3);
  Serial.print(F("Recalled slot "));
  Serial.println(slot);
  printAngles();
}

void listPoses() {
  Serial.println(F("--- Saved Poses ---"));
  for (int s = 1; s <= MAX_SLOTS; s++) {
    int addr = (s - 1) * 5;
    Serial.print(F("Slot "));
    Serial.print(s);
    Serial.print(F(": "));
    if (EEPROM.read(addr) == EEPROM_MAGIC) {
      Serial.print(EEPROM.read(addr + 1)); Serial.print(',');
      Serial.print(EEPROM.read(addr + 2)); Serial.print(',');
      Serial.print(EEPROM.read(addr + 3)); Serial.print(',');
      Serial.println(EEPROM.read(addr + 4));
    } else {
      Serial.println(F("(empty)"));
    }
  }
}

bool executeToken(String tok) {
  tok.trim();
  if (tok.length() == 0) return true;

  char cmd = tok.charAt(0);

  // Multi-joint move: M90,100,80,20
  if (cmd == 'M' || cmd == 'm') {
    int c1 = tok.indexOf(',');
    int c2 = tok.indexOf(',', c1 + 1);
    int c3 = tok.indexOf(',', c2 + 1);
    if (c1 < 0 || c2 < 0 || c3 < 0) {
      Serial.println(F("ERR: Use Mbase,shoulder,elbow,gripper"));
      return false;
    }
    int b = tok.substring(1, c1).toInt();
    int s = tok.substring(c1 + 1, c2).toInt();
    int e = tok.substring(c2 + 1, c3).toInt();
    int g = tok.substring(c3 + 1).toInt();
    moveSmooth(b, s, e, g);
    printAngles();
    return true;
  }

  // Exact assignment: b=90, s=120, e=90, g=60, t=5, v=20
  if (tok.length() >= 3 && tok.charAt(1) == '=') {
    int val = tok.substring(2).toInt();
    if (cmd == 'b')      { moveSmooth(val, curPos[1], curPos[2], curPos[3]); printAngles(); return true; }
    else if (cmd == 's') { moveSmooth(curPos[0], val, curPos[2], curPos[3]); printAngles(); return true; }
    else if (cmd == 'e') { moveSmooth(curPos[0], curPos[1], val, curPos[3]); printAngles(); return true; }
    else if (cmd == 'g') { moveSmooth(curPos[0], curPos[1], curPos[2], val); printAngles(); return true; }
    else if (cmd == 't') { stepSize = constrain(val, 1, 45); Serial.print(F("Step=")); Serial.println(stepSize); return true; }
    else if (cmd == 'v') { stepDelay = constrain(val, 5, 100); Serial.print(F("Delay=")); Serial.println(stepDelay); return true; }
  }

  // Nudge commands with optional repeat count: a, d3, w2, s, i, k2
  if (cmd == 'a' || cmd == 'd' || cmd == 'w' || cmd == 's' || cmd == 'i' || cmd == 'k') {
    int mult = 1;
    if (tok.length() > 1) {
      mult = tok.substring(1).toInt();
      if (mult <= 0) mult = 1;
    }
    int delta = stepSize * mult;
    int t[4] = { curPos[0], curPos[1], curPos[2], curPos[3] };

    if (cmd == 'a') t[0] -= delta;
    if (cmd == 'd') t[0] += delta;
    if (cmd == 'w') t[1] += delta;
    if (cmd == 's') t[1] -= delta;
    if (cmd == 'i') t[2] += delta;
    if (cmd == 'k') t[2] -= delta;

    moveSmooth(t[0], t[1], t[2], t[3]);
    printAngles();
    return true;
  }

  // Gripper open / close
  if (cmd == 'o') { moveSmooth(curPos[0], curPos[1], curPos[2], GRIP_OPEN); printAngles(); return true; }
  if (cmd == 'c') { moveSmooth(curPos[0], curPos[1], curPos[2], GRIP_CLOSED); printAngles(); return true; }

  // Presets (gripper stays as-is so you don't drop an item)
  if (cmd == 'H') { moveSmooth(HOME_BASE, HOME_SHOULDER, HOME_ELBOW, curPos[3]); printAngles(); return true; }
  if (cmd == 'U') { moveSmooth(curPos[0], HOME_SHOULDER, HOME_ELBOW, curPos[3]); printAngles(); return true; }
  if (cmd == 'B') { moveSmooth(BIN_BASE, BIN_SHOULDER, BIN_ELBOW, curPos[3]); printAngles(); return true; }

  // Save / Recall / List poses
  if (cmd == 'x' && tok.length() >= 2) { savePose(tok.substring(1).toInt()); return true; }
  if (cmd == 'r' && tok.length() >= 2) { recallPose(tok.substring(1).toInt()); return true; }
  if (cmd == 'l') { listPoses(); return true; }

  // Info / Help
  if (cmd == 'q') { printAngles(); return true; }
  if (cmd == '?') { printHelp(); return true; }

  Serial.print(F("ERR: Unknown command '"));
  Serial.print(tok);
  Serial.println(F("' (type ? for help)"));
  return false;
}

void setup() {
  Serial.begin(9600);

  // Attach servos and move immediately to Home pose
  servos[0].attach(PIN_BASE);
  servos[1].attach(PIN_SHOULDER);
  servos[2].attach(PIN_ELBOW);
  servos[3].attach(PIN_GRIPPER);

  for (int i = 0; i < 4; i++) {
    servos[i].write(curPos[i]);
  }
  delay(500);

  Serial.println(F("READY"));
  printAngles();
}

void loop() {
  if (Serial.available() > 0) {
    String line = Serial.readStringUntil('\n');
    line.trim();
    if (line.length() == 0) return;

    // Split line by spaces so you can chain commands (e.g. "d3 o k2")
    int start = 0;
    while (start < (int)line.length()) {
      int spaceIdx = line.indexOf(' ', start);
      String token = (spaceIdx == -1) ? line.substring(start) : line.substring(start, spaceIdx);
      if (!executeToken(token)) break; // Stop on first bad token
      if (spaceIdx == -1) break;
      start = spaceIdx + 1;
    }
  }
}
