/*
 * Headless single- or multi-angle plane-wave channel capture for the CPPA6427 lab probe.
 * Derived from the CUSDK 2.6.4 native btcc/ccmde programming patterns.
 * For teaching-phantom use only.
 */

#include "BeamDef.h"
#include "BeamEnsembleDef.h"
#include "CSUtils.h"
#include "DataDumper.h"
#include "DataProcessor.h"
#include "FCOS.h"
#include "FiringDef.h"
#include "FrameDef.h"
#include "PhasedArrayProbe.h"
#include "PlatformCapabilities.h"
#include "ScanData.h"
#include "ScanDef.h"
#include "SubFrameDef.h"
#include "TGC.h"
#include "USEngine.h"
#include "USConstants.h"
#include "USPlatformMgr.h"
#include "csLogger.h"
#include "cs_rv.h"
#include "cmd/AddFrame.h"
#include "cmd/SetAAF.h"
#include "cmd/SetClock.h"
#include "cmd/SetDecimFiltBypass.h"
#include "cmd/SetDecimFiltCoeffs.h"
#include "cmd/SetDecimFiltDecimation.h"
#include "cmd/SetHPF.h"
#include "cmd/SetLNA.h"
#include "cmd/SetPRF.h"
#include "cmd/SetTGC.h"
#include "cmd/SetTimeout.h"
#include "cmd/SetTransmitVoltage.h"
#include "firCoeffs.h"

#include <algorithm>
#include <boost/bind.hpp>
#include <boost/thread/thread.hpp>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <exception>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

using namespace cs;
using namespace std;

namespace {

struct Options {
  uint16 frames;
  double prf; // compounded frame rate in Hz (firing PRF = prf * anglesDeg.size())
  double txFreq;
  uint16 cycles;
  vector<double> anglesDeg;
  double startDepth;
  double endDepth;
  uint16 decimation;
  uint16 voltage;
  uint16 gain;
  double speed;
  uint16 mapping;
  bool preflight;

  Options()
      : frames(200), prf(500.0), txFreq(2.5e6), cycles(3), startDepth(0.005),
        endDepth(0.080), decimation(4), voltage(60), gain(40), speed(1540.0),
        mapping(1), preflight(false) {
    anglesDeg.push_back(-20.0);
    anglesDeg.push_back(-10.0);
    anglesDeg.push_back(0.0);
    anglesDeg.push_back(10.0);
    anglesDeg.push_back(20.0);
  }
};

double parseDouble(const char *name, const char *value) {
  char *end = NULL;
  double result = strtod(value, &end);
  if (!end || *end != '\0')
    CS_THROW("Invalid value for " << name << ": " << value);
  return result;
}

long parseLong(const char *name, const char *value) {
  char *end = NULL;
  long result = strtol(value, &end, 10);
  if (!end || *end != '\0')
    CS_THROW("Invalid value for " << name << ": " << value);
  return result;
}

vector<double> parseAngleList(const char *value) {
  vector<double> result;
  stringstream ss(value);
  string token;
  while (getline(ss, token, ',')) {
    if (token.empty())
      CS_THROW("Empty angle entry in --angles: " << value);
    result.push_back(parseDouble("--angles", token.c_str()));
  }
  if (result.empty())
    CS_THROW("At least one angle must be supplied to --angles");
  return result;
}

void printHelp() {
  cout << "plane_wave_capture options:\n"
       << "  --frames N            compounded frames in the burst (default 200)\n"
       << "  --prf HZ              compounded frame rate (default 500; firing PRF = K * prf)\n"
       << "  --tx-frequency HZ     transmit frequency (default 2500000)\n"
       << "  --cycles N            transmit cycles (default 3)\n"
       << "  --angles A1,A2,...    comma-separated steering angles in deg (default -20,-10,0,10,20)\n"
       << "  --angle DEG           single steering angle in deg (overrides --angles)\n"
       << "  --start-depth M       capture start depth (default 0.005)\n"
       << "  --end-depth M         capture end depth (default 0.080)\n"
       << "  --decimation N        2, 4, 8, 16, or 32 (default 4)\n"
       << "  --voltage VPP         transmit voltage; hard limit 60 (default 60)\n"
       << "  --gain DB             constant VGA gain across depth (default 40)\n"
       << "  --speed MPS           speed of sound (default 1540)\n"
       << "  --mapping N           probe mapping (CPPA6427 lab default 1)\n"
       << "  --preflight           report hardware/license support only\n";
}

Options parseOptions(int argc, char **argv) {
  Options o;
  for (int i = 1; i < argc; ++i) {
    string key(argv[i]);
    if (key == "--help" || key == "-h") {
      printHelp();
      exit(0);
    }
    if (key == "--preflight") {
      o.preflight = true;
      continue;
    }
    if (i + 1 >= argc)
      CS_THROW("Missing value after " << key);
    const char *value = argv[++i];
    if (key == "--frames")
      o.frames = (uint16)parseLong(key.c_str(), value);
    else if (key == "--prf")
      o.prf = parseDouble(key.c_str(), value);
    else if (key == "--tx-frequency")
      o.txFreq = parseDouble(key.c_str(), value);
    else if (key == "--cycles")
      o.cycles = (uint16)parseLong(key.c_str(), value);
    else if (key == "--angle") {
      o.anglesDeg.clear();
      o.anglesDeg.push_back(parseDouble(key.c_str(), value));
    } else if (key == "--angles")
      o.anglesDeg = parseAngleList(value);
    else if (key == "--start-depth")
      o.startDepth = parseDouble(key.c_str(), value);
    else if (key == "--end-depth")
      o.endDepth = parseDouble(key.c_str(), value);
    else if (key == "--decimation")
      o.decimation = (uint16)parseLong(key.c_str(), value);
    else if (key == "--voltage")
      o.voltage = (uint16)parseLong(key.c_str(), value);
    else if (key == "--gain")
      o.gain = (uint16)parseLong(key.c_str(), value);
    else if (key == "--speed")
      o.speed = parseDouble(key.c_str(), value);
    else if (key == "--mapping")
      o.mapping = (uint16)parseLong(key.c_str(), value);
    else
      CS_THROW("Unknown option: " << key);
  }
  if (o.frames < 2 || o.frames > 1000)
    CS_THROW("frames must be 2..1000");
  if (o.anglesDeg.empty() || o.anglesDeg.size() > 15)
    CS_THROW("number of compounding angles must be 1..15");
  for (size_t k = 0; k < o.anglesDeg.size(); ++k) {
    if (fabs(o.anglesDeg[k]) > 25.0)
      CS_THROW("plane-wave steering angle (" << o.anglesDeg[k]
               << " deg) exceeds +/-25 degrees");
  }
  const double firingPrf = o.prf * (double)o.anglesDeg.size();
  if (o.prf <= 0 || firingPrf > 10000.0)
    CS_THROW("firing PRF (prf * num_angles = " << firingPrf
             << " Hz) must be in (0, 10000] Hz");
  if (o.txFreq < 2e6 || o.txFreq > 4e6)
    CS_THROW("CPPA6427 TX frequency must be 2..4 MHz");
  if (o.cycles < 1 || o.cycles > 4)
    CS_THROW("cycles must be 1..4");
  if (o.startDepth < 0 || o.endDepth <= o.startDepth || o.endDepth > 0.12)
    CS_THROW("capture end depth must be greater than start depth and no more than 0.12 m");
  const double rawClockHz = 40e6;
  const double expectedRawSamples =
      2.0 * (o.endDepth - o.startDepth) / o.speed * rawClockHz;
  if (expectedRawSamples > 8192.0)
    CS_THROW("capture depth span (" << (o.endDepth - o.startDepth)
             << " m) exceeds 8192 raw 40 MHz ADC samples");
  const double maxPrf = o.speed / (2.0 * o.endDepth);
  if (firingPrf > maxPrf)
    CS_THROW("firing PRF (" << firingPrf
             << " Hz) exceeds range-ambiguity limit (" << maxPrf
             << " Hz) for end depth " << o.endDepth << " m");
  if (!(o.decimation == 2 || o.decimation == 4 || o.decimation == 8 ||
        o.decimation == 16 || o.decimation == 32))
    CS_THROW("decimation must be 2, 4, 8, 16, or 32");
  if (o.voltage < 5 || o.voltage > 60)
    CS_THROW("voltage must be 5..60 Vpp");
  return o;
}

map<uint16, vector<vector<double> > > makeCoeffMap() {
  map<uint16, vector<vector<double> > > result;
  vector<vector<double> > c2(32), c4(32), c8(32), c16(32), c32(32);
  for (uint32 i = 0; i < 32; ++i) {
    c2[i].assign(myCoeffs2[i], myCoeffs2[i] + 2 * 8);
    c4[i].assign(myCoeffs4[i], myCoeffs4[i] + 4 * 8);
    c8[i].assign(myCoeffs8[i], myCoeffs8[i] + 8 * 8);
    c16[i].assign(myCoeffs16[i], myCoeffs16[i] + 16 * 8);
    c32[i].assign(myCoeffs32[i], myCoeffs32[i] + 32 * 8);
  }
  result[2] = c2;
  result[4] = c4;
  result[8] = c8;
  result[16] = c16;
  result[32] = c32;
  return result;
}

class BurstProcessor : public DataProcessor {
public:
  BurstProcessor(PlatformHandle &ph, const ScanDef &scan, USEngine &engine,
                 uint16 frames, uint32 minSamplesPerBeam)
      : DataProcessor(ph), scan_(&scan), engine_(&engine), frames_(frames),
        minSamplesPerBeam_(minSamplesPerBeam), count_(0) {
    setStorageSize(frames);
    skipStorageStage(STAGE0, true);
    skipStorageStage(STAGE2, true);
    skipStorageStage(STAGE3, true);
    skipStorageStage(STAGE4, true);
  }

  virtual int process(ScanData *) {
    ++count_;
    if (count_ == 1 || count_ % 25 == 0 || count_ == frames_)
      cout << "Captured " << count_ << "/" << frames_ << " compounded frames"
           << endl;
    if (count_ >= frames_) {
      engine_->stop();
      deque<ScanData *> frames = getStoredData(STAGE1);
      if (frames.size() != frames_)
        CS_THROW("Stage-1 storage contains " << frames.size()
                 << " frames; expected " << frames_);
      if (frames[0]->samplesPerBeam < minSamplesPerBeam_)
        CS_THROW("Recorded samplesPerBeam (" << frames[0]->samplesPerBeam
                 << ") is shorter than required for requested depth window ("
                 << minSamplesPerBeam_
                 << "); rebuild plane_wave_capture and verify depth settings");
      for (uint32 i = 0; i < frames.size(); ++i)
        DataDumper::dump(frames[i], scan_, this);
      cout << "Dumped " << frames.size()
           << " Stage-1 channel-capture frames (" << frames[0]->numBeams
           << " angle(s)/frame x " << frames[0]->samplesPerBeam
           << " samples/channel)" << endl;
      done = true;
    }
    return CS_SUCCESS;
  }

  static volatile bool done;

private:
  const ScanDef *scan_;
  USEngine *engine_;
  uint16 frames_;
  uint32 minSamplesPerBeam_;
  uint16 count_;
};

volatile bool BurstProcessor::done = false;

void runEngine(USEngine *engine, DataProcessor *processor) {
  engine->run(*processor);
}

PlatformHandle &discoverAndCheck() {
  PlatformHandle *platforms[USPlatformMgr::MAX_HANDLES];
  uint32 count = USPlatformMgr::instance()->discoverPlatforms(platforms);
  if (count != 1)
    CS_THROW("Expected exactly one platform; found " << count);
  PlatformHandle &ph = *platforms[0];
  FCOS fcos = USPlatformMgr::getFCOSBits(ph);
  PlatformCapabilities caps = USPlatformMgr::getPlatformCapabilities(ph);
  cout << "Licensed channels: " << caps.SYS_LICENSED_CHANNELS << endl;
  cout << "Advanced mode: " << (fcos.isSW_FCOS_advmde_active() ? "yes" : "no")
       << endl;
  cout << "Capture & Dump: " << (fcos.isSW_FCOS_capdmp_active() ? "yes" : "no")
       << endl;
  cout << "Channel capture/rfmode: "
       << (fcos.isSW_FCOS_rfmode_active() ? "yes" : "no") << endl;
  if (!fcos.isSW_FCOS_advmde_active())
    CS_THROW("Advanced-mode license is not active");
  if (!fcos.isSW_FCOS_capdmp_active())
    CS_THROW("Capture & Dump license is not active");
  if (!fcos.isSW_FCOS_rfmode_active())
    CS_THROW("Channel Capture/rfmode license is not active");
  if (caps.SYS_LICENSED_CHANNELS < 64)
    CS_THROW("This lab requires 64 licensed channels");
  return ph;
}

const ScanDef &createPlaneWaveScan(PlatformHandle &ph, const Options &o) {
  const uint32 elements = 64;
  const double aperture = 0.016;
  const double pitch = aperture / elements;
  const double clockHz = 40e6;
  const double oversample = 4.0;
  const double pi = 3.14159265358979323846;

  const Probe &probe = PhasedArrayProbe::createProbe(
      ph, "noSN", "CCPA6427", 2e6, 4e6, 120, o.mapping, aperture, elements,
      0.0965, 1, true, 200);
  const ScanDef &scan =
      ScanDef::createScanDef(ph, probe, true, o.speed, RX_BUFFER_SZ);
  scan.update(SetClock(RX, INP_CLK1, false, 1, 40000000));
  scan.update(SetClock(TX, INP_CLK1, false, 1, 40000000));

  vector<PulseVal> pulse;
  pulse.push_back(GND);
  uint32 half = (uint32)(clockHz * oversample / o.txFreq / 2.0 + 0.5);
  for (uint16 cycle = 0; cycle < o.cycles; ++cycle) {
    for (uint32 i = 0; i < half; ++i)
      pulse.push_back(POSV0);
    pulse.push_back(GND);
    for (uint32 i = 0; i < half; ++i)
      pulse.push_back(NEGV0);
    pulse.push_back(GND);
  }
  if (pulse.size() > MAX_WAVE_TABLE_SHORT_PULSE_LEN)
    CS_THROW("Requested waveform exceeds short-pulse memory");

  vector<vector<PulseVal> > waves(elements, pulse);
  vector<vector<double> > rxDelays(elements, vector<double>(16, 0.0));
  vector<vector<double> > rxWeights(elements, vector<double>(16, 1.0));
  vector<bool> piezoMap(elements, true);
  vector<const BeamEnsembleDef *> ensembles;

  // Positive theta steers toward +x (left edge x < 0 fires first, right edge x > 0 fires later).
  for (size_t k = 0; k < o.anglesDeg.size(); ++k) {
    const double theta = o.anglesDeg[k] * pi / 180.0;
    vector<double> delays(elements, 0.0);
    double minimum = 1e30;
    for (uint32 e = 0; e < elements; ++e) {
      double x = ((double)e - (elements - 1) / 2.0) * pitch;
      delays[e] = x * sin(theta) / o.speed * clockHz * oversample;
      minimum = std::min(minimum, delays[e]);
    }
    for (uint32 e = 0; e < elements; ++e)
      delays[e] -= minimum;

    const BeamDef &tx = BeamDef::createTXBeamDef(ph, waves, delays, 1.0);
    const BeamDef &rx = BeamDef::createRXBeamDef(ph, rxDelays, rxWeights);
    vector<const BeamDef *> rxDefs(1, &rx);
    const FiringDef &firing =
        FiringDef::createFiringDef(ph, tx, rxDefs, piezoMap);
    const BeamEnsembleDef &ensemble =
        BeamEnsembleDef::createBeamEnsembleDef(ph, 0.0, 1, firing);
    ensembles.push_back(&ensemble);
  }

  const uint16 numAngles = (uint16)ensembles.size();
  // Focal depth is metadata for full-custom beams; keep inside [startDepth, endDepth].
  const SubFrameDef &subframe = SubFrameDef::createSubFrameDef(
      ph, LINEAR, numAngles, 1, o.txFreq, o.cycles, o.startDepth, o.endDepth,
      o.endDepth, 1.0, 1.0, RECTANGULAR, 0.0, 0.0, ensembles);
  const FrameDef &frame = FrameDef::createFrameDef(ph, CHCAP, subframe);
  scan.update(AddFrame(frame));

  const double firingPrf = o.prf * (double)numAngles;
  frame.update(SetPRF(firingPrf, 1));
  frame.update(SetTransmitVoltage(o.voltage));

  // Constant hardware VGA gain across depth (depth compensation is applied in post-processing).
  vector<TGC_Profile *> tgc;
  for (double z = 0.01; z <= o.endDepth + 1e-6; z += 0.01)
    tgc.push_back(new TGC_Profile(z, o.gain));
  frame.update(SetTGC(tgc, 0, 0.0, 0.0, 0.0, 50000.0, 200000.0));

  scan.update(SetLNA(18.5, 200));
  scan.update(SetAAF(15000000));
  scan.update(SetHPF(898000, false));
  scan.update(SetDecimFiltBypass(false));
  scan.update(SetDecimFiltDecimation(o.decimation));
  map<uint16, vector<vector<double> > > coeffs = makeCoeffMap();
  subframe.update(SetDecimFiltCoeffs(coeffs[o.decimation], 0));
  scan.update(SetTimeout(500, true));

  cout << "Configured " << numAngles << "-angle plane-wave scan (";
  for (size_t k = 0; k < o.anglesDeg.size(); ++k)
    cout << (k ? ", " : "") << o.anglesDeg[k] << " deg";
  cout << "), frame rate " << o.prf << " Hz (firing PRF " << firingPrf
       << " Hz), constant VGA gain " << o.gain << " dB" << endl;
  return scan;
}

} // namespace

int main(int argc, char **argv) {
  setenv("CS_CCMODE", "1", 1);
  setenv("CS_AFE_NO_AUTOCFG", "1", 1);
  csLogger::setSevLvl("PWI", csLogger::LS_INFO);
  try {
    Options options = parseOptions(argc, argv);
    PlatformHandle &ph = discoverAndCheck();
    if (options.preflight) {
      cout << "Plane-wave preflight passed." << endl;
      return 0;
    }
    const ScanDef &scan = createPlaneWaveScan(ph, options);
    USEngine engine(ph);
    engine.setBlocking(true);
    engine.setScanDef(scan);
    const uint32 expectedSamples =
        (uint32)(2.0 * (options.endDepth - options.startDepth) / options.speed *
                 (40e6 / options.decimation));
    const uint32 minSamples = expectedSamples > 16 ? expectedSamples - 16 : 1;
    BurstProcessor processor(ph, scan, engine, options.frames, minSamples);
    boost::thread thread(boost::bind(runEngine, &engine, &processor));
    csuSleep(1000);
    engine.start();
    while (!BurstProcessor::done)
      csuSleep(100);
    engine.tearDown();
    thread.join();
    cout << "Plane-wave burst complete." << endl;
    return 0;
  } catch (csException &e) {
    cerr << "CUSDK error: " << e.what() << endl;
  } catch (std::exception &e) {
    cerr << "Error: " << e.what() << endl;
  }
  return 1;
}
