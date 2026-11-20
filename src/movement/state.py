class RobotState:
    def __init__(self):
        self.yellow_stack = 5
        self.blue_stack = 5
        self.red_stack = 5
        self.pallet_matrix = [
            [0,0,0],
            [0,0,0],
            [0,0,0]
        ]

state = RobotState()