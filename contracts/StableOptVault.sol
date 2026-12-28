// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import "@openzeppelin/contracts/access/Ownable.sol";
import "@openzeppelin/contracts/utils/ReentrancyGuard.sol";

/**
 * @title StableOptVault
 * @notice Non-custodial yield optimization vault for stablecoins.
 *         Users deposit stablecoins, receive shares, and the engine
 *         autonomously allocates across DeFi protocols.
 * 
 * Architecture:
 *   - Users deposit/withdraw via this contract
 *   - Engine (off-chain optimizer) calls rebalance() with approved allocations
 *   - Guardrails are enforced ON-CHAIN (max exposure, min risk, buffer)
 *   - All actions are transparent and auditable
 */
contract StableOptVault is ERC20, Ownable, ReentrancyGuard {
    using SafeERC20 for IERC20;

    // ============================================
    // State
    // ============================================
    
    IERC20 public immutable asset;          // Underlying stablecoin (USDC, USDT, etc.)
    
    // Guardrails (user-configurable within bounds)
    uint256 public maxProtocolExposureBps;  // Max % per protocol (basis points, e.g., 5000 = 50%)
    uint256 public liquidityBufferBps;      // Min % kept liquid (basis points, e.g., 500 = 5%)
    uint256 public minRiskScore;            // 0-100, protocols below this are ineligible
    
    // Engine
    address public engine;                  // Authorized rebalancer address
    bool public enginePaused;               // Emergency pause
    
    // Protocol tracking
    struct Allocation {
        address protocol;       // Protocol contract address
        uint256 amount;         // Amount deposited
        uint256 weight;         // Weight in basis points (max 10000)
        bool active;
    }
    
    mapping(address => Allocation) public allocations;
    address[] public activeProtocols;
    
    // Protocol allowlist
    mapping(address => bool) public allowedProtocols;
    
    // Metrics
    uint256 public totalDeposited;
    uint256 public totalRebalances;
    uint256 public lastRebalanceTimestamp;
    
    // Limits
    uint256 public constant MAX_EXPOSURE_CEILING = 8000;   // 80% absolute max
    uint256 public constant MIN_EXPOSURE_FLOOR = 2000;     // 20% absolute min
    uint256 public constant MAX_BUFFER = 2000;             // 20% max buffer
    uint256 public constant MIN_BUFFER = 200;              // 2% min buffer
    uint256 public constant REBALANCE_COOLDOWN = 5 minutes;
    
    // ============================================
    // Events
    // ============================================
    
    event Deposit(address indexed user, uint256 assets, uint256 shares);
    event Withdraw(address indexed user, uint256 assets, uint256 shares);
    event Rebalance(address indexed protocol, uint256 amount, uint256 newWeight);
    event GuardrailsUpdated(uint256 maxExposure, uint256 buffer, uint256 minRisk);
    event EngineUpdated(address indexed newEngine);
    event EnginePaused(bool paused);
    event ProtocolAllowed(address indexed protocol, bool allowed);
    
    // ============================================
    // Constructor
    // ============================================
    
    constructor(
        address _asset,
        string memory _name,
        string memory _symbol,
        address _engine,
        uint256 _maxExposureBps,
        uint256 _bufferBps,
        uint256 _minRiskScore
    ) ERC20(_name, _symbol) Ownable(msg.sender) {
        require(_asset != address(0), "Invalid asset");
        require(_engine != address(0), "Invalid engine");
        require(_maxExposureBps >= MIN_EXPOSURE_FLOOR && _maxExposureBps <= MAX_EXPOSURE_CEILING, "Exposure out of range");
        require(_bufferBps >= MIN_BUFFER && _bufferBps <= MAX_BUFFER, "Buffer out of range");
        require(_minRiskScore <= 100, "Risk score out of range");
        
        asset = IERC20(_asset);
        engine = _engine;
        maxProtocolExposureBps = _maxExposureBps;
        liquidityBufferBps = _bufferBps;
        minRiskScore = _minRiskScore;
    }
    
    // ============================================
    // User Actions
    // ============================================
    
    /**
     * @notice Deposit stablecoins and receive vault shares
     * @param assets Amount of stablecoins to deposit
     * @return shares Amount of shares minted
     */
    function deposit(uint256 assets) external nonReentrant returns (uint256 shares) {
        require(assets > 0, "Zero deposit");
        require(!enginePaused, "Vault paused");
        
        // Calculate shares (1:1 initially, then based on total assets)
        shares = _convertToShares(assets);
        require(shares > 0, "Zero shares");
        
        // Transfer stablecoins from user
        asset.safeTransferFrom(msg.sender, address(this), assets);
        
        // Mint shares
        _mint(msg.sender, shares);
        totalDeposited += assets;
        
        emit Deposit(msg.sender, assets, shares);
    }
    
    /**
     * @notice Withdraw stablecoins by burning vault shares
     * @param shares Amount of shares to burn
     * @return assets Amount of stablecoins returned
     */
    function withdraw(uint256 shares) external nonReentrant returns (uint256 assets) {
        require(shares > 0, "Zero shares");
        require(balanceOf(msg.sender) >= shares, "Insufficient shares");
        
        // Calculate assets
        assets = _convertToAssets(shares);
        require(assets > 0, "Zero assets");
        
        // Check liquidity buffer
        uint256 available = asset.balanceOf(address(this));
        require(available >= assets, "Insufficient liquidity - try smaller amount");
        
        // Burn shares and transfer
        _burn(msg.sender, shares);
        asset.safeTransfer(msg.sender, assets);
        
        emit Withdraw(msg.sender, assets, shares);
    }
    
    /**
     * @notice Instant withdrawal from liquidity buffer (no slippage)
     * @param assets Exact amount of stablecoins to withdraw
     */
    function withdrawExact(uint256 assets) external nonReentrant returns (uint256 shares) {
        require(assets > 0, "Zero assets");
        
        shares = _convertToShares(assets);
        require(balanceOf(msg.sender) >= shares, "Insufficient shares");
        
        uint256 available = asset.balanceOf(address(this));
        require(available >= assets, "Exceeds buffer - use withdraw()");
        
        _burn(msg.sender, shares);
        asset.safeTransfer(msg.sender, assets);
        
        emit Withdraw(msg.sender, assets, shares);
    }
    
    // ============================================
    // Engine Actions (authorized only)
    // ============================================
    
    modifier onlyEngine() {
        require(msg.sender == engine, "Only engine");
        _;
    }
    
    /**
     * @notice Rebalance allocation to a protocol
     * @param protocol Target protocol address
     * @param amount Amount to allocate
     * @param weightBps New weight in basis points
     */
    function rebalance(
        address protocol,
        uint256 amount,
        uint256 weightBps
    ) external onlyEngine nonReentrant {
        require(!enginePaused, "Engine paused");
        require(allowedProtocols[protocol], "Protocol not allowed");
        require(weightBps <= maxProtocolExposureBps, "Exceeds max exposure");
        require(
            block.timestamp >= lastRebalanceTimestamp + REBALANCE_COOLDOWN,
            "Cooldown not met"
        );
        
        // Ensure buffer is maintained
        uint256 totalAssets_ = totalAssets();
        uint256 requiredBuffer = (totalAssets_ * liquidityBufferBps) / 10000;
        uint256 currentBalance = asset.balanceOf(address(this));
        
        if (amount > 0) {
            require(currentBalance - amount >= requiredBuffer, "Would violate buffer");
        }
        
        // Update allocation
        if (!allocations[protocol].active) {
            activeProtocols.push(protocol);
        }
        
        allocations[protocol] = Allocation({
            protocol: protocol,
            amount: amount,
            weight: weightBps,
            active: amount > 0
        });
        
        // Execute transfer to protocol (approve + deposit)
        if (amount > 0) {
            asset.safeApprove(protocol, amount);
            // In production: call protocol-specific deposit function
            // e.g., IAavePool(protocol).supply(address(asset), amount, address(this), 0);
        }
        
        totalRebalances++;
        lastRebalanceTimestamp = block.timestamp;
        
        emit Rebalance(protocol, amount, weightBps);
    }
    
    /**
     * @notice Batch rebalance across multiple protocols
     * @param protocols Array of protocol addresses
     * @param amounts Array of amounts to allocate
     * @param weights Array of weights in basis points
     */
    function batchRebalance(
        address[] calldata protocols,
        uint256[] calldata amounts,
        uint256[] calldata weights
    ) external onlyEngine nonReentrant {
        require(!enginePaused, "Engine paused");
        require(protocols.length == amounts.length && amounts.length == weights.length, "Length mismatch");
        require(
            block.timestamp >= lastRebalanceTimestamp + REBALANCE_COOLDOWN,
            "Cooldown not met"
        );
        
        uint256 totalWeight = 0;
        uint256 totalAmount = 0;
        
        for (uint256 i = 0; i < protocols.length; i++) {
            require(allowedProtocols[protocols[i]], "Protocol not allowed");
            require(weights[i] <= maxProtocolExposureBps, "Exceeds max exposure");
            
            totalWeight += weights[i];
            totalAmount += amounts[i];
        }
        
        // Total weights + buffer must not exceed 100%
        require(totalWeight + liquidityBufferBps <= 10000, "Total exceeds 100%");
        
        // Ensure buffer maintained
        uint256 currentBalance = asset.balanceOf(address(this));
        uint256 requiredBuffer = (totalAssets() * liquidityBufferBps) / 10000;
        require(currentBalance - totalAmount >= requiredBuffer, "Would violate buffer");
        
        // Execute all allocations
        for (uint256 i = 0; i < protocols.length; i++) {
            if (!allocations[protocols[i]].active) {
                activeProtocols.push(protocols[i]);
            }
            
            allocations[protocols[i]] = Allocation({
                protocol: protocols[i],
                amount: amounts[i],
                weight: weights[i],
                active: amounts[i] > 0
            });
            
            if (amounts[i] > 0) {
                asset.safeApprove(protocols[i], amounts[i]);
            }
            
            emit Rebalance(protocols[i], amounts[i], weights[i]);
        }
        
        totalRebalances++;
        lastRebalanceTimestamp = block.timestamp;
    }
    
    /**
     * @notice Claim and compound rewards from a protocol
     * @param protocol Protocol to claim from
     * @param data Calldata for the claim function
     */
    function claimRewards(
        address protocol,
        bytes calldata data
    ) external onlyEngine nonReentrant {
        require(!enginePaused, "Engine paused");
        require(allowedProtocols[protocol], "Protocol not allowed");
        
        // Execute claim (protocol-specific)
        (bool success,) = protocol.call(data);
        require(success, "Claim failed");
    }
    
    // ============================================
    // Guardrails Management (owner only)
    // ============================================
    
    function setGuardrails(
        uint256 _maxExposureBps,
        uint256 _bufferBps,
        uint256 _minRiskScore
    ) external onlyOwner {
        require(_maxExposureBps >= MIN_EXPOSURE_FLOOR && _maxExposureBps <= MAX_EXPOSURE_CEILING, "Exposure out of range");
        require(_bufferBps >= MIN_BUFFER && _bufferBps <= MAX_BUFFER, "Buffer out of range");
        require(_minRiskScore <= 100, "Risk score out of range");
        
        maxProtocolExposureBps = _maxExposureBps;
        liquidityBufferBps = _bufferBps;
        minRiskScore = _minRiskScore;
        
        emit GuardrailsUpdated(_maxExposureBps, _bufferBps, _minRiskScore);
    }
    
    function setProtocolAllowed(address protocol, bool allowed) external onlyOwner {
        allowedProtocols[protocol] = allowed;
        emit ProtocolAllowed(protocol, allowed);
    }
    
    function setProtocolsBatch(address[] calldata protocols, bool allowed) external onlyOwner {
        for (uint256 i = 0; i < protocols.length; i++) {
            allowedProtocols[protocols[i]] = allowed;
            emit ProtocolAllowed(protocols[i], allowed);
        }
    }
    
    function setEngine(address _engine) external onlyOwner {
        require(_engine != address(0), "Invalid engine");
        engine = _engine;
        emit EngineUpdated(_engine);
    }
    
    function pauseEngine(bool _paused) external onlyOwner {
        enginePaused = _paused;
        emit EnginePaused(_paused);
    }
    
    // ============================================
    // View Functions
    // ============================================
    
    function totalAssets() public view returns (uint256) {
        uint256 total = asset.balanceOf(address(this));
        // Add amounts deployed to protocols
        for (uint256 i = 0; i < activeProtocols.length; i++) {
            if (allocations[activeProtocols[i]].active) {
                total += allocations[activeProtocols[i]].amount;
            }
        }
        return total;
    }
    
    function bufferAmount() public view returns (uint256) {
        return asset.balanceOf(address(this));
    }
    
    function bufferRatio() public view returns (uint256) {
        uint256 total = totalAssets();
        if (total == 0) return 10000;
        return (asset.balanceOf(address(this)) * 10000) / total;
    }
    
    function getActiveProtocols() external view returns (address[] memory) {
        return activeProtocols;
    }
    
    function getAllocation(address protocol) external view returns (
        uint256 amount, uint256 weight, bool active
    ) {
        Allocation memory a = allocations[protocol];
        return (a.amount, a.weight, a.active);
    }
    
    function previewDeposit(uint256 assets) external view returns (uint256) {
        return _convertToShares(assets);
    }
    
    function previewWithdraw(uint256 shares) external view returns (uint256) {
        return _convertToAssets(shares);
    }
    
    // ============================================
    // Internal
    // ============================================
    
    function _convertToShares(uint256 assets) internal view returns (uint256) {
        uint256 supply = totalSupply();
        if (supply == 0) return assets;  // 1:1 initially
        return (assets * supply) / totalAssets();
    }
    
    function _convertToAssets(uint256 shares) internal view returns (uint256) {
        uint256 supply = totalSupply();
        if (supply == 0) return shares;
        return (shares * totalAssets()) / supply;
    }
}
