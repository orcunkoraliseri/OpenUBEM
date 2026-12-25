WSHP = [
    "z", "t", "autosize", "autosize", "", "", "", "Flow/Person", "0.01", "0.0", "0", "", "", "DrawThrough",
    "0.55575", "622.5", "0.9", "Coil:Cooling:WaterToAirHeatPump:EquationFit", "autosize", "autosize",
    "4.68797046053858", "Coil:Heating:WaterToAirHeatPump:EquationFit", "autosize", "4.2", "", "autosize", "2.5",
    "60", "0.01", "60", "", "Electric",
]
FANCOIL = [
    "z", "t", "autosize", "", "", "Flow/Person", "0.01", "0.0", "0", "", "0.52", "331.17", "0.9", "1.0",
    "ChilledWater", "", "14.0", "HotWater", "", "50.0",
]
PTAC = [
    "z", "t", "autosize", "autosize", "autosize", "", "", "Flow/Person", "0.01", "0.0", "0", "", "", "DrawThrough",
    "0.7", "75", "0.9", "SingleSpeedDX", "", "autosize", "autosize", "3.81", "Gas", "", "autosize", "0.8",
]
PLANTS = {
    "wshp": {
        "HVACTEMPLATE:PLANT:MIXEDWATERLOOP": "L,,Intermittent,Default,,,33,,20,ConstantFlow,179352,SinglePump,Yes,Yes,Water,5.6,SequentialLoad",
        "HVACTEMPLATE:PLANT:BOILER": "B,HotWaterBoiler,autosize,0.8,NaturalGas,1,1,0,1.1,1,100,MixedWater",
    },
    "fancoil": {
        "HVACTEMPLATE:PLANT:BOILER": "B,CondensingHotWaterBoiler,autosize,0.945,NaturalGas,1,1,0,1.1,1,100,HotWater",
        "HVACTEMPLATE:PLANT:CHILLEDWATERLOOP": "C,,Intermittent,Default,,,6.67,ConstantPrimaryNoSecondary,179352,179352,Default,,,,29.4,179352,None,12.2,15.6,6.7,26.7,SinglePump,SinglePump,SinglePump,Yes,Yes,Yes,Yes,Water,8.33,,SequentialLoad,SequentialLoad",
        "HVACTEMPLATE:PLANT:CHILLER": "H,ElectricCentrifugalChiller,autosize,3.108,WaterCooled,1,1,0,1,1,0.25,5",
        "HVACTEMPLATE:PLANT:HOTWATERLOOP": "W,,Intermittent,Default,,,60,ConstantFlow,179352,None,82.2,-6.7,65.6,10.0,SinglePump,Yes,Yes,Water,11.0,,SequentialLoad",
        "HVACTEMPLATE:PLANT:TOWER": "T,TwoSpeed,autosize,autosize,autosize,autosize,autosize,1,1,ChilledWater",
    },
    "ptac": {},
}
ZONES = {"wshp": WSHP, "fancoil": FANCOIL, "ptac": PTAC}
RECORD = {
    "heat": [4000.0, 21.1, 0.0057, -8.0, 0.0009], "cool": [6000.0, 23.9, 0.0095, 33.0, 0.016],
    "sf_heat": 1.0, "sf_cool": 1.0, "v_oa": 0.05, "supply_max": None, "t_cool": 14.0, "t_heat": 50.0,
}


def spec(kind):
    from openubem.gpusim import us_other_systems as other

    plant = {k: v.split(",") for k, v in PLANTS[kind].items()}
    return other.unit_spec(kind, ZONES[kind], plant)
